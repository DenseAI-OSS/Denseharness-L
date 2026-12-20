def register(mcp, episode):
    entries: list[str] = []

    @mcp.tool()
    async def notes(text: str | None = None) -> dict:
        """Keep short notes for later in this episode, such as a demonstrated order or task progress.

        Pass text to append a note. Omit text to read all notes in order, even after
        context compaction. Each episode starts with an empty list.
        """
        if text is None:
            return {"notes": entries.copy()}
        text = text.strip()
        if not text:
            raise ValueError("Note text must not be empty.")
        entries.append(text)
        return {"saved": True}
