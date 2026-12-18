"""Read actual OpenAI-compatible chat chunks without exposing unvalidated JSON."""
import json
import re
import time


MAX_STREAM_JSON = 100_000


def field_prefix(content, key):
    """Return the decoded prefix of one JSON string field, including partial chunks."""
    match = re.search(r'"' + re.escape(key) + r'"\s*:\s*"', content)
    if not match:
        return '', False
    raw = content[match.end():]
    end = 0
    closed = False
    while end < len(raw):
        char = raw[end]
        if char == '"':
            closed = True
            break
        if char == '\\':
            if end + 1 >= len(raw):
                break
            if raw[end + 1] == 'u' and end + 5 >= len(raw):
                break
            end += 6 if raw[end + 1] == 'u' else 2
        else:
            end += 1
    try:
        return json.loads('"' + raw[:end] + '"'), closed
    except (ValueError, TypeError):
        return '', False


def _safe_prefix(text, private_text, closed):
    if not private_text:
        return text
    # Private CV material is never sent while a sentence is still forming.
    # Suppress a complete sentence if it copies a meaningful CV fragment.
    end = len(text) if closed else max((m.end() for m in re.finditer(r'[.!?](?:\s|$)', text)), default=0)
    candidate = text[:end]
    fragments = [part.strip() for part in re.split(r'[\n.!?]+', candidate) if len(part.strip()) >= 20]
    if any(part in private_text for part in fragments):
        return ''
    return candidate


def collect(provider_stream, key, *, private_text=''):
    """Yield verified-field previews from provider chunks; return full raw JSON."""
    content = ''
    sent = ''
    finish_reason = None
    usage = None
    started = time.monotonic()
    try:
        for chunk in provider_stream:
            if time.monotonic() - started > 120:
                raise TimeoutError('The AI stream exceeded the two-minute generation limit.')
            choices = getattr(chunk, 'choices', None) or []
            for choice in choices:
                delta = getattr(getattr(choice, 'delta', None), 'content', None) or ''
                if isinstance(delta, str):
                    content += delta
                if getattr(choice, 'finish_reason', None):
                    finish_reason = choice.finish_reason
            if len(content) > MAX_STREAM_JSON:
                raise ValueError('The AI response exceeded the safe streaming limit.')
            if getattr(chunk, 'usage', None):
                usage = chunk.usage.model_dump()
            prefix, closed = field_prefix(content, key)
            safe = _safe_prefix(prefix, private_text, closed)
            if safe.startswith(sent) and len(safe) > len(sent):
                yield safe[len(sent):]
                sent = safe
    finally:
        close = getattr(provider_stream, 'close', None)
        if close:
            close()
    return content, finish_reason, usage
