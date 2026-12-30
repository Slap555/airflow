PUNCTUATION = frozenset(".,;:?!")


def separate_turn(text: str, needs_space: bool) -> str:
    if needs_space and text and not text[0].isspace() and text[0] not in PUNCTUATION:
        return " " + text

    return text
