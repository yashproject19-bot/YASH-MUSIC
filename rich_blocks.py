"""Official Bot API rich-message block payloads, no network or dependencies."""
def blocks_for(heading, lines, rows=()):
    blocks = [{"type":"heading","size":2,"text":str(heading)}, {"type":"divider"}]
    blocks.extend({"type":"paragraph","text":str(line)} for line in lines if str(line).strip())
    for row in rows:
        buttons = []
        for item in row:
            button = {k:v for k,v in item.items() if k in ("text","style","callback_data","url","copy_text")}
            if button.get("text") and sum(k in button for k in ("callback_data","url","copy_text")) == 1:
                buttons.append(button)
        if buttons:
            blocks.append({"type":"buttons","align":"center","buttons":buttons})
    return blocks
