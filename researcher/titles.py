"""Human-readable display names; identifiers and research directions stay separate."""
import re


def short_title(value, fallback="Research run"):
    text = " ".join(str(value or "").split())
    # Older exporters append a storage slug to an otherwise readable title.
    text = re.sub(r"\s+[·|]\s+[\w]+(?:[-_][\w]+)+$", "", text)
    text = re.sub(r"[-_:]?[0-9a-f]{32,64}\b", "", text, flags=re.I)
    if re.fullmatch(r"[\w:-]+", text) and re.search("[-_:]", text):
        text = re.sub(r"[-_:]+", " ", text).strip()
    if not text:
        text = str(fallback or "Research run").replace("_", " ")
    if len(text) > 60:
        text = re.split(r"(?<=[.!?])\s|[;\n]", text, maxsplit=1)[0]
        text = re.sub(r"^Use .*? to (?:test|evaluate|compare) ", "", text, flags=re.I)
        text = re.sub(r"^(?:Plan one controlled test of|Evaluate (?:one |a )?(?:simple )?|Test whether)\s*", "", text, flags=re.I)
        text = re.split(r"\s+(?:using|with the original|on the existing|using the saved)\s+", text, maxsplit=1, flags=re.I)[0]
        if len(text) > 60:
            text = text[:61].rsplit(" ", 1)[0][:60]
        text = re.sub(r"\s+(?:the|a|of|to|on|and|with|for|an)$", "", text, flags=re.I)
    text = text.strip(" .,:;—")
    return text[:1].upper() + text[1:]
