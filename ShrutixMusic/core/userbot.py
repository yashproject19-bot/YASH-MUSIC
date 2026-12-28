from pyrogram import Client
import config
from ..logging import LOGGER

assistants = []
assistantids = []

class Userbot:
    def __init__(self):
        for index, session in enumerate((config.STRING1, config.STRING2, config.STRING3, config.STRING4, config.STRING5), 1):
            client = Client(name=f"YashAssistant{index}", api_id=config.API_ID,
                            api_hash=config.API_HASH, session_string=session,
                            in_memory=True, no_updates=True) if session else None
            setattr(self, ("one", "two", "three", "four", "five")[index-1], client)

    async def start(self):
        for index, name in enumerate(("one", "two", "three", "four", "five"), 1):
            client = getattr(self, name)
            if client is None:
                continue
            await client.start()
            client.id = client.me.id
            client.name = client.me.mention
            client.username = client.me.username
            assistants.append(index)
            assistantids.append(client.id)
            LOGGER(__name__).info("Assistant %s connected", index)
        if not assistants:
            raise RuntimeError("No assistant session is configured")

    async def stop(self):
        for index in assistants[:]:
            client = getattr(self, ("one", "two", "three", "four", "five")[index-1])
            await client.stop()
        assistants.clear()
        assistantids.clear()
