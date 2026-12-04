"""Resume file storage: S3 in production, ./uploads on your laptop."""
import asyncio
import io
import uuid
from pathlib import Path

from pypdf import PdfReader

from app.config import settings


async def save_resume(user_id: uuid.UUID, data: bytes) -> str:
    key = f"resumes/{user_id}/{uuid.uuid4().hex}.pdf"
    if settings.s3_bucket:
        import boto3  # credentials come from the EC2 IAM role (or ~/.aws locally)
        s3 = boto3.client("s3", region_name=settings.aws_region)
        await asyncio.to_thread(s3.put_object, Bucket=settings.s3_bucket, Key=key, Body=data,
                                ContentType="application/pdf", ServerSideEncryption="AES256")
        return f"s3://{settings.s3_bucket}/{key}"
    path = Path(settings.local_upload_dir) / key
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return str(path)


def pdf_to_text(data: bytes) -> str:
    reader = PdfReader(io.BytesIO(data))
    return "\n".join((page.extract_text() or "") for page in reader.pages).strip()
