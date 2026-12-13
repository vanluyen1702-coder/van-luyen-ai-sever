
import os
import uuid
import asyncio
import tempfile
import subprocess
from pathlib import Path
from typing import Optional

import fal_client
import httpx
import imageio_ffmpeg

from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.responses import HTMLResponse, FileResponse
from pydantic import BaseModel
from starlette.background import BackgroundTask

app = FastAPI(
    title="VAN LUYEN AI",
    version="2.0.0"
)

MAX_UPLOAD = 100 * 1024 * 1024
MAX_OUTPUT = 250 * 1024 * 1024
MODEL_ID = os.getenv(
    "FAL_MODEL_ID",
    "fal-ai/wan-25-preview/text-to-video"
)

TEMP_DIR = Path(tempfile.gettempdir()) / "van_luyen_ai"
TEMP_DIR.mkdir(exist_ok=True)


def cleanup(*paths):
    for path in paths:
        try:
            Path(path).unlink(missing_ok=True)
        except Exception:
            pass


def find_video_url(data):
    if isinstance(data, dict):
        video = data.get("video")
        if isinstance(video, dict) and video.get("url"):
            return video["url"]

        if isinstance(video, str):
            return video

        for value in data.values():
            result = find_video_url(value)
            if result:
                return result

    elif isinstance(data, list):
        for value in data:
            result = find_video_url(value)
            if result:
                return result

    return None


async def download_video(url, destination):
    if not url.startswith("https://"):
        raise HTTPException(502, "Video URL không hợp lệ")

    total = 0

    async with httpx.AsyncClient(
        timeout=180,
        follow_redirects=False
    ) as client:
        async with client.stream("GET", url) as response:
            response.raise_for_status()

            content_type = response.headers.get(
                "content-type", ""
            )

            if "video" not in content_type and "octet-stream" not in content_type:
                raise HTTPException(502, "Dữ liệu trả về không phải video")

            with open(destination, "wb") as output:
                async for chunk in response.aiter_bytes(1024 * 1024):
                    total += len(chunk)

                    if total > MAX_OUTPUT:
                        raise HTTPException(413, "Video đầu ra quá lớn")

                    output.write(chunk)


def transcode_video(source, destination):
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()

    command = [
        ffmpeg,
        "-y",
        "-i", str(source),
        "-map", "0:v:0",
        "-map", "0:a?",
        "-vf", "scale='min(1280,iw)':-2",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "23",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "128k",
        "-movflags", "+faststart",
        str(destination)
    ]

    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        timeout=180
    )

    if result.returncode != 0:
        raise RuntimeError("FFmpeg: " + result.stderr[-1500:])

    if not destination.exists() or destination.stat().st_size == 0:
        raise RuntimeError("Không tạo được video MP4")


class GenerateRequest(BaseModel):
    prompt: str


@app.get("/", response_class=HTMLResponse)
async def home():
    return HTML


@app.get("/health")
async def health():
    return {
        "status": "online",
        "name": "VAN LUYEN AI",
        "version": "2.0.0",
        "video_generation": bool(os.getenv("FAL_KEY"))
    }


@app.post("/generate")
async def generate_video(request: GenerateRequest):
    prompt = request.prompt.strip()

    if len(prompt) < 5:
        raise HTTPException(400, "Mô tả video quá ngắn")

    if len(prompt) > 2000:
        raise HTTPException(400, "Mô tả tối đa 2000 ký tự")

    if not os.getenv("FAL_KEY"):
        raise HTTPException(503, "Máy chủ chưa cài FAL_KEY")

    output = TEMP_DIR / f"{uuid.uuid4()}.mp4"

    try:
        result = await asyncio.to_thread(
            fal_client.subscribe,
            MODEL_ID,
            arguments={"prompt": prompt}
        )

        video_url = find_video_url(result)

        if not video_url:
            raise RuntimeError("AI không trả về đường dẫn video")

        await download_video(video_url, output)

        return FileResponse(
            output,
            media_type="video/mp4",
            filename="van-luyen-ai.mp4",
            background=BackgroundTask(cleanup, output)
        )

    except HTTPException:
        cleanup(output)
        raise
    except Exception as error:
        cleanup(output)
        raise HTTPException(502, f"Lỗi tạo video: {str(error)[:500]}")


@app.post("/upload")
async def upload_video(file: UploadFile = File(...)):
    if not file.filename:
        raise HTTPException(400, "Chưa chọn video")

    extension = Path(file.filename).suffix.lower()

    if extension not in [".mp4", ".mov", ".m4v", ".webm", ".avi"]:
        raise HTTPException(400, "Định dạng video không hỗ trợ")

    source = TEMP_DIR / f"{uuid.uuid4()}{extension}"
    output = TEMP_DIR / f"{uuid.uuid4()}.mp4"

    try:
        size = 0

        with open(source, "wb") as destination:
            while True:
                chunk = await file.read(1024 * 1024)

                if not chunk:
                    break

                size += len(chunk)

                if size > MAX_UPLOAD:
                    raise HTTPException(
                        413, "Video tải lên tối đa 100 MB"
                    )

                destination.write(chunk)

        if size == 0:
            raise HTTPException(400, "Video trống")

        await asyncio.to_thread(
            transcode_video,
            source,
            output
        )

        return FileResponse(
            output,
            media_type="video/mp4",
            filename="van-luyen-export.mp4",
            background=BackgroundTask(cleanup, source, output)
        )

    except HTTPException:
        cleanup(source, output)
        raise
    except subprocess.TimeoutExpired:
        cleanup(source, output)
        raise HTTPException(408, "Xử lý video quá thời gian")
    except Exception as error:
        cleanup(source, output)
        raise HTTPException(500, f"Lỗi xử lý video: {str(error)[:500]}")
    finally:
        await file.close()


HTML = """
<!DOCTYPE html>
<html lang="vi">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>VĂN LUYỆN AI</title>
<style>
*{box-sizing:border-box}
body{
 margin:0;background:#080b17;color:white;
 font-family:Arial,sans-serif;
 min-height:100vh;
}
header{
 padding:25px 18px;text-align:center;
 background:linear-gradient(120deg,#101a38,#32105d);
 border-bottom:1px solid #5c3aff;
}
h1{color:#a98bff;letter-spacing:3px}
main{max-width:760px;margin:30px auto;padding:15px}
.card{
 background:#11182a;border:1px solid #333c65;
 border-radius:17px;padding:22px;margin-bottom:22px;
 box-shadow:0 0 25px #28105c33;
}
h2{color:#bba2ff}
textarea,input{
 width:100%;padding:14px;margin:12px 0;
 background:#080d1d;color:white;
 border:1px solid #5545a8;border-radius:10px;
 font-size:15px;
}
textarea{height:125px;resize:vertical}
button{
 width:100%;padding:15px;margin-top:10px;
 background:linear-gradient(90deg,#673bff,#a02cff);
 color:white;border:0;border-radius:10px;
 font-size:16px;font-weight:bold;
 cursor:pointer;
}
button:disabled{opacity:.5}
.status{color:#c2b4ff;margin-top:14px;white-space:pre-wrap}
video{width:100%;margin-top:15px;border-radius:12px;background:black}
.download{
 display:block;text-align:center;margin-top:15px;
 padding:13px;background:#168b65;color:white;
 border-radius:9px;text-decoration:none;
}
small{color:#aab2cb}
</style>
</head>
<body>
<header>
<h1>VĂN LUYỆN AI</h1>
<p>AI VIDEO GENERATOR & VIDEO EXPORT</p>
<small>CREATE • PROCESS • EXPORT</small>
</header>

<main>
<section class="card">
<h2>✦ AI TẠO VIDEO</h2>
<p>Nhập mô tả để AI tạo video cho bạn.</p>
<textarea id="prompt" maxlength="2000"
placeholder="Ví dụ: Một thành phố tương lai với ánh đèn neon, camera bay qua các tòa nhà..."></textarea>
<button id="generate" onclick="generate()">TẠO VIDEO AI</button>
<div class="status" id="generateStatus"></div>
<div id="generateResult"></div>
</section>

<section class="card">
<h2>▣ TẢI VIDEO VÀ XUẤT MP4</h2>
<p>Chọn video có sẵn trong điện thoại.</p>
<input id="videoFile" type="file"
accept="video/mp4,video/quicktime,video/webm,video/x-msvideo">
<button id="upload" onclick="upload()">XỬ LÝ VÀ XUẤT VIDEO</button>
<div class="status" id="uploadStatus"></div>
<div id="uploadResult"></div>
</section>
</main>

<script>
async function saveVideo(response, target, filename){
 if(!response.ok){
  let message="Có lỗi xảy ra";
  try{
   const data=await response.json();
   message=data.detail || message;
  }catch(e){}
  throw new Error(message);
 }
 const blob=await response.blob();
 const url=URL.createObjectURL(blob);
 target.innerHTML=`
 <video controls playsinline src="${url}"></video>
 <a class="download" href="${url}" download="${filename}">
 TẢI VIDEO MP4 VỀ ĐIỆN THOẠI
 </a>`;
}

async function generate(){
 const prompt=document.getElementById("prompt").value.trim();
 const button=document.getElementById("generate");
 const status=document.getElementById("generateStatus");
 const result=document.getElementById("generateResult");

 if(prompt.length<5){status.textContent="Hãy nhập mô tả video.";return;}

 button.disabled=true;
 result.innerHTML="";
 status.textContent="AI đang tạo video. Quá trình có thể mất vài phút...";

 try{
  const response=await fetch("/generate",{
   method:"POST",
   headers:{"Content-Type":"application/json"},
   body:JSON.stringify({prompt})
  });
  await saveVideo(response,result,"van-luyen-ai.mp4");
  status.textContent="Tạo video thành công!";
 }catch(error){
  status.textContent="Lỗi: "+error.message;
 }finally{
  button.disabled=false;
 }
}

async function upload(){
 const file=document.getElementById("videoFile").files[0];
 const button=document.getElementById("upload");
 const status=document.getElementById("uploadStatus");
 const result=document.getElementById("uploadResult");

 if(!file){status.textContent="Hãy chọn video trước.";return;}

 button.disabled=true;
 result.innerHTML="";
 status.textContent="Đang xử lý và xuất MP4...";

 try{
  const form=new FormData();
  form.append("file",file);

  const response=await fetch("/upload",{
   method:"POST",
   body:form
  });

  await saveVideo(response,result,"van-luyen-export.mp4");
  status.textContent="Xuất video thành công!";
 }catch(error){
  status.textContent="Lỗi: "+error.message;
 }finally{
  button.disabled=false;
 }
}
</script>
</body>
</html>
"""
    
