"""Compatibility cleanup for the pinned py-tgcalls 0.9.7 engine."""
import asyncio

TERMINAL_CALL_ERRORS = ("GROUPCALL_FORBIDDEN", "PARTICIPANT_JOIN_MISSING", "GROUPCALL_INVALID")

def terminal_call_error(value):
    return any(code in str(value).upper() for code in TERMINAL_CALL_ERRORS)

async def detach_local_call(engine, chat_id):
    """Stop the local native pipe even when Telegram's call no longer exists.

    0.9.7 leave_group_call checks the remote call first and raises before it
    stops its local pipe for an ended VC. Use its own close-event wire message.
    This adapter is deliberately pinned and covered with the wheel's protocol.
    """
    engine._call_holder.remove_call(chat_id)
    engine._cache_user_peer.pop(chat_id)
    await asyncio.wait_for(engine._binding.send({
        "action": "leave_call", "chat_id": chat_id, "type": "closed_voice_chat",
    }), timeout=10)

def install_terminal_status_cleanup(engine, on_terminal):
    original = engine._set_video_call_status
    pending = set()
    tasks = set()

    async def finish(chat_id):
        try:
            await on_terminal(chat_id)
        finally:
            pending.discard(chat_id)

    async def wrapped(params):
        result = await original(params)
        if terminal_call_error(result.get("result", "")):
            chat_id = int(params["chat_id"])
            if chat_id not in pending:
                pending.add(chat_id)
                task = asyncio.create_task(finish(chat_id))
                tasks.add(task)
                task.add_done_callback(tasks.discard)
        return result

    engine._set_video_call_status = wrapped
    # Retain references while native callback cleanup is in flight.
    engine._yash_cleanup_tasks = tasks
