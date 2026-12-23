import os, time, hmac, hashlib, json, base64, subprocess, tempfile, threading, uuid, secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode
import boto3, httpx, psycopg
from psycopg.rows import dict_row
from botocore.config import Config
from cryptography.fernet import Fernet
from dotenv import load_dotenv
from fastapi import FastAPI, APIRouter, Depends, HTTPException, Header, UploadFile
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

load_dotenv()
E=os.environ
G="https://graph.instagram.com"; V=E.get("IG_API_VERSION","v26.0")
fernet=Fernet(E["TOKEN_KEY"])
s3=boto3.client("s3",endpoint_url=E.get("S3_ENDPOINT") or None,region_name=E.get("S3_REGION","auto"),config=Config(signature_version="s3v4"))

def q(sql,*a):
    with psycopg.connect(E["DATABASE_URL"],autocommit=True,row_factory=dict_row) as c:
        cur=c.execute(sql,a or None)
        return cur.fetchall() if cur.description else []
def url(key): return s3.generate_presigned_url("get_object",Params={"Bucket":E["S3_BUCKET"],"Key":key},ExpiresIn=7200)
def sign(exp): return f"{exp}."+hmac.new(E["SECRET_KEY"].encode(),str(exp).encode(),hashlib.sha256).hexdigest()
def valid(t):
    try: return hmac.compare_digest(t,sign(int(t.split(".")[0]))) and int(t.split(".")[0])>time.time()
    except ValueError: return False
def auth(authorization:str=Header("")):
    if not valid(authorization.removeprefix("Bearer ")): raise HTTPException(401,"Please log in")

class IGError(Exception): pass
def ig(method,u,**kw):
    r=httpx.request(method,u,timeout=60,**kw)
    d=r.json()
    if r.is_error or "error" in d:
        e=d.get("error",{})
        msg=e.get("error_user_msg") or e.get("message") or d.get("error_message") or "Instagram request failed"
        if e.get("code")==190: msg="Token expired or revoked. Reconnect Instagram. "+msg
        raise IGError(msg)
    return d
def account():
    a=q("SELECT * FROM account")
    if not a: raise IGError("Instagram is not connected")
    if a[0]["expires_at"]<datetime.now(timezone.utc): raise IGError("Token expired. Reconnect Instagram")
    return a[0], {"Authorization":"Bearer "+fernet.decrypt(a[0]["token"].encode()).decode()}

def publish(p):
    pid=p["id"]
    a,h=account(); base=f"{G}/{V}/{a['ig_id']}"; cid=p["container_id"]
    if not cid:
        cid=ig("POST",base+"/media",headers=h,data={"media_type":"REELS","video_url":url(p["s3_key"]),
            "caption":p["caption"],"share_to_feed":str(p["share_to_feed"]).lower()})["id"]
        q("UPDATE posts SET container_id=%s WHERE id=%s",cid,pid)
    for _ in range(60):
        s=ig("GET",f"{G}/{V}/{cid}",headers=h,params={"fields":"status_code,status"})
        if s["status_code"]=="FINISHED": break
        if s["status_code"] in("ERROR","EXPIRED"):
            q("UPDATE posts SET container_id=NULL WHERE id=%s",pid)
            raise IGError("Processing failed: "+s.get("status",s["status_code"]))
        if s["status_code"]=="PUBLISHED": raise RuntimeError("Container already published")
        time.sleep(10)
    else: raise IGError("Still processing after 10 minutes. Retry later")
    q("UPDATE posts SET publish_attempted=true WHERE id=%s",pid)
    try: mid=ig("POST",base+"/media_publish",headers=h,data={"creation_id":cid})["id"]
    except IGError:
        q("UPDATE posts SET publish_attempted=false WHERE id=%s",pid); raise  # Instagram explicitly refused
    q("UPDATE posts SET status='published',media_id=%s,published_at=now(),error=NULL WHERE id=%s",mid,pid)

def worker():
    # Postgres is the job queue. Run exactly one backend process.
    q("UPDATE posts SET status=CASE WHEN publish_attempted THEN 'unknown' ELSE 'scheduled' END WHERE status='publishing'")
    while True:
        try:
            for a in q("SELECT * FROM account WHERE expires_at<now()+interval '10 days' AND expires_at>now() AND refreshed_at<now()-interval '1 day'"):
                d=ig("GET",G+"/refresh_access_token",params={"grant_type":"ig_refresh_token","access_token":fernet.decrypt(a["token"].encode()).decode()})
                q("UPDATE account SET token=%s,expires_at=%s,refreshed_at=now()",fernet.encrypt(d["access_token"].encode()).decode(),
                  datetime.now(timezone.utc)+timedelta(seconds=d["expires_in"]))
        except Exception as e: print("refresh failed:",type(e).__name__)
        try:
            for p in q("""UPDATE posts SET status='publishing' WHERE id=(SELECT id FROM posts WHERE status='scheduled'
                AND scheduled_at<=now() ORDER BY scheduled_at LIMIT 1 FOR UPDATE SKIP LOCKED) RETURNING *"""):
                try: publish(p)
                except Exception as e:
                    msg=str(e) if isinstance(e,(IGError,RuntimeError)) else f"Network or server error ({type(e).__name__})"
                    q("UPDATE posts SET status=CASE WHEN publish_attempted OR %s THEN 'unknown' ELSE 'failed' END,error=%s WHERE id=%s",
                      "already published" in msg,msg,p["id"])
        except Exception as e: print("worker:",type(e).__name__)
        time.sleep(5)

app=FastAPI()
api=APIRouter(prefix="/api",dependencies=[Depends(auth)])
@app.on_event("startup")
def start():
    q(open(os.path.join(os.path.dirname(__file__),"schema.sql")).read())
    threading.Thread(target=worker,daemon=True).start()

class Login(BaseModel): password:str
@app.post("/api/login")
def login(b:Login):
    time.sleep(1)
    if not hmac.compare_digest(b.password.encode(),E["APP_PASSWORD"].encode()): raise HTTPException(401,"Wrong password")
    return {"token":sign(int(time.time())+86400)}

@api.get("/instagram/connect")
def connect():
    return {"url":"https://www.instagram.com/oauth/authorize?"+urlencode({"client_id":E["IG_APP_ID"],"redirect_uri":E["IG_REDIRECT_URI"],
        "response_type":"code","scope":"instagram_business_basic,instagram_business_content_publish","state":sign(int(time.time())+600)})}
@app.get("/auth/callback")
def callback(state:str="",code:str=""):
    back=E.get("FRONTEND_URL","http://localhost:5173")
    if not valid(state) or not code: return RedirectResponse(back+"?ig=failed")
    try:
        d=ig("POST","https://api.instagram.com/oauth/access_token",data={"client_id":E["IG_APP_ID"],"client_secret":E["IG_APP_SECRET"],
            "grant_type":"authorization_code","redirect_uri":E["IG_REDIRECT_URI"],"code":code})
        d=d.get("data",[d])[0]
        l=ig("GET",G+"/access_token",params={"grant_type":"ig_exchange_token","client_secret":E["IG_APP_SECRET"],"access_token":d["access_token"]})
        me=ig("GET",f"{G}/{V}/me",params={"fields":"user_id,username,profile_picture_url"},headers={"Authorization":"Bearer "+l["access_token"]})
        q("DELETE FROM account")
        q("INSERT INTO account(ig_id,username,picture,token,expires_at) VALUES(%s,%s,%s,%s,%s)",me["user_id"],me["username"],
          me.get("profile_picture_url"),fernet.encrypt(l["access_token"].encode()).decode(),datetime.now(timezone.utc)+timedelta(seconds=l["expires_in"]))
    except Exception: return RedirectResponse(back+"?ig=failed")
    return RedirectResponse(back+"?ig=connected")
@api.delete("/instagram")
def disconnect(): q("DELETE FROM account"); return {}

@api.get("/state")
def state():
    a=q("SELECT username,picture,expires_at FROM account")
    posts=q("SELECT * FROM posts ORDER BY id DESC")
    for p in posts: p["url"]=url(p.pop("s3_key"))
    return {"account":a[0] if a else None,"posts":posts}

@api.post("/videos")
def upload(file:UploadFile):
    ext=os.path.splitext(file.filename or "")[1].lower()
    if ext not in(".mp4",".mov"): raise HTTPException(400,"Use an MP4 or MOV file")
    with tempfile.NamedTemporaryFile(suffix=ext) as t:
        size=0
        while chunk:=file.file.read(1<<20):
            size+=len(chunk)
            if size>300*1024*1024: raise HTTPException(400,"Maximum size is 300 MB")
            t.write(chunk)
        t.flush()
        try:
            d=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_streams","-show_format","-of","json",t.name],timeout=60))
            v=next(s for s in d["streams"] if s["codec_type"]=="video")
            dur=float(d["format"]["duration"]); n,m=map(int,v["avg_frame_rate"].split("/")); fps=n/m
        except Exception: raise HTTPException(400,"This file is not a readable video")
        audio=[s for s in d["streams"] if s["codec_type"]=="audio"]
        bad=[msg for ok,msg in [(3<=dur<=900,"length must be 3 s to 15 min"),(v["codec_name"] in("h264","hevc"),"video must be H.264 or HEVC"),
            (all(s["codec_name"]=="aac" for s in audio),"audio must be AAC"),(22.9<=fps<=60.1,"frame rate must be 23 to 60 fps"),
            (v["width"]<=1920,"width must be 1920 px or less")] if not ok]
        if bad: raise HTTPException(400,"; ".join(bad))
        key=f"reels/{uuid.uuid4()}{ext}"
        s3.upload_file(t.name,E["S3_BUCKET"],key,ExtraArgs={"ContentType":"video/mp4" if ext==".mp4" else "video/quicktime"})
    return q("INSERT INTO posts(s3_key,filename,size,duration) VALUES(%s,%s,%s,%s) RETURNING id",key,file.filename,size,dur)[0]

class Ask(BaseModel):
    instruction:str="Prepare this video for Instagram"; tone:str="Aesthetic"; caption:str=""; now:str=""
@api.post("/videos/{pid}/ai")
def ai(pid:int,b:Ask):
    p=q("SELECT * FROM posts WHERE id=%s",pid)
    if not p: raise HTTPException(404,"Not found")
    p=p[0]
    with tempfile.TemporaryDirectory() as d:
        parts=[]
        for i in range(4):
            f=f"{d}/{i}.jpg"
            subprocess.run(["ffmpeg","-v","error","-ss",str(p["duration"]*(i+.5)/4),"-i",url(p["s3_key"]),"-frames:v","1","-vf","scale=512:-2",f],timeout=90)
            if os.path.exists(f): parts.append({"inline_data":{"mime_type":"image/jpeg","data":base64.b64encode(open(f,"rb").read()).decode()}})
    parts.append({"text":f"""These are frames from a Reel (no audio). Tone: {b.tone}. Request: {b.instruction}. Current caption: {b.caption}.
User's local time now: {b.now}. Return JSON: summary, short, long (both with emojis and a call to action), hashtags (string, max 30),
schedule_at (ISO 8601 with the user's offset if a time was requested, else null). Do not invent facts the frames don't show."""})
    r=httpx.post(f"https://generativelanguage.googleapis.com/v1beta/models/{E['GEMINI_MODEL']}:generateContent",timeout=90,
        headers={"x-goog-api-key":E["GEMINI_API_KEY"]},json={"contents":[{"parts":parts}],"generationConfig":{"responseMimeType":"application/json"}})
    if r.is_error: raise HTTPException(502,f"AI request failed ({r.status_code})")
    try: return json.loads(r.json()["candidates"][0]["content"]["parts"][0]["text"])
    except Exception: raise HTTPException(502,"AI returned an unreadable answer. Try again")

class Edit(BaseModel):
    caption:str; share_to_feed:bool=True; action:str="draft"; scheduled_at:datetime|None=None
@api.put("/posts/{pid}")
def edit(pid:int,b:Edit):
    if len(b.caption)>2200 or b.caption.count("#")>30: raise HTTPException(400,"Limit: 2200 characters and 30 hashtags")
    when,status=None,"draft"
    if b.action=="publish": when,status=datetime.now(timezone.utc),"scheduled"
    elif b.action=="schedule":
        if not b.scheduled_at or not b.scheduled_at.tzinfo or b.scheduled_at<=datetime.now(timezone.utc): raise HTTPException(400,"Pick a future time")
        when,status=b.scheduled_at,"scheduled"
    if status=="scheduled" and not q("SELECT 1 FROM account"): raise HTTPException(400,"Connect Instagram first")
    # A changed caption needs a new container. 'publishing', 'published', 'unknown' are locked.
    if not q("""UPDATE posts SET caption=%s,share_to_feed=%s,status=%s,scheduled_at=%s,container_id=NULL,error=NULL
        WHERE id=%s AND status IN('draft','scheduled','failed') RETURNING id""",b.caption,b.share_to_feed,status,when,pid):
        raise HTTPException(409,"This post can no longer be changed")
    return {}
@api.delete("/posts/{pid}")
def remove(pid:int):
    for p in q("DELETE FROM posts WHERE id=%s AND status<>'publishing' RETURNING s3_key",pid): s3.delete_object(Bucket=E["S3_BUCKET"],Key=p["s3_key"])
    return {}
app.include_router(api)
