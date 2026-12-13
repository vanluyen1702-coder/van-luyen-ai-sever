
from fastapi import FastAPI, UploadFile, HTTPException
from pathlib import Path
import uuid

app = FastAPI(title="VAN LUYEN AI")

@app.get("/")
def home():
    return {
        "name": "VAN LUYEN AI",
        "status": "online"
    }

@app.post("/upload")
async def upload_video(file: UploadFile):
    if not file.filename.lower().endswith(".mp4"):
        raise HTTPException(400, "Chi ho tro MP4")

    filename = f"{uuid.uuid4()}.mp4"
    path = Path("/tmp") / filename

    size = 0
    try:
        with path.open("wb") as f:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > 50 * 1024 * 1024:
                    raise HTTPException(413, "Video qua lon")
                f.write(chunk)
    except Exception:
        path.unlink(missing_ok=True)
        raise

    return {"status": "uploaded", "filename": filename}
