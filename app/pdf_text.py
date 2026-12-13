"""Reads the text of a PDF in a separate process with a time and memory limit, so that a huge or malicious file can't
freeze or crash the app. The process itself is this file: PDF on stdin, text on stdout."""
import asyncio
import sys

TIMEOUT = 20            # seconds
MEMORY = 1024 ** 3      # bytes
MAX_PAGES = 30
MAX_CHARS = 60_000      # far longer than any real resume
_slots = asyncio.Semaphore(2)


class UnreadablePdf(Exception):
    pass


async def pdf_to_text(data: bytes) -> str:
    async with _slots:
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "app.pdf_text", stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE)
        try:
            out, err = await asyncio.wait_for(process.communicate(data), TIMEOUT)
        except asyncio.TimeoutError:
            raise UnreadablePdf("took too long")
        finally:  # also when the visitor disconnects
            if process.returncode is None:
                process.kill()
                await process.wait()
    if process.returncode:
        lines = err.decode(errors="replace").strip().splitlines()
        raise UnreadablePdf(lines[-1][:200] if lines else f"exit code {process.returncode}")
    return out.decode()


def _main() -> None:
    import io
    import resource

    from pypdf import PdfReader

    resource.setrlimit(resource.RLIMIT_CPU, (TIMEOUT, TIMEOUT))
    if sys.platform == "linux":  # macOS doesn't support this one
        resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))
    parts, size = [], 0
    for page in PdfReader(io.BytesIO(sys.stdin.buffer.read())).pages[:MAX_PAGES]:
        parts.append(page.extract_text() or "")
        size += len(parts[-1])
        if size > MAX_CHARS:
            break
    text = "\n".join(parts).strip()[:MAX_CHARS]
    sys.stdout.buffer.write(text.encode(errors="replace"))


if __name__ == "__main__":
    _main()
