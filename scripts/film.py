"""Render a captioned visual replay from offline execution records."""
from pathlib import Path
import json,subprocess,os,shutil,sys
from PIL import Image,ImageDraw,ImageFont
from functools import lru_cache
ROOT=Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0,str(ROOT))
from cogshield.engine import clock,fixture,baseline
R=json.load(open(ROOT/"examples/replay.json",encoding="utf8"))
FF=os.getenv("FFMPEG") or shutil.which("ffmpeg") or r"C:\Program Files\Shotcut\ffmpeg.exe"
K="#0C3440"; W="#FFFFFF"; G="#107563"; M="#4E6871"; P="#E6F4EC"; A="#A64C28"
@lru_cache(None)
def font(n,b):
    return ImageFont.truetype(os.getenv("FONT_BOLD" if b else "FONT_REG") or ("C:/Windows/Fonts/malgunbd.ttf" if b else "C:/Windows/Fonts/malgun.ttf"),n)
def text(x,y,s,n=23,c=K,b=True):
    draw.text((x,y),s,font=font(n,b),fill=c,anchor="lt")
def box(x,y,w,h,c,r=18):
    draw.rounded_rectangle((x,y,x+w,y+h),r,fill=c)
scenes=[
("08:30","집중이 잘되는 시간은 언제일까?","지난 14일의 기록",0,"오전 9시 30분부터 11시까지 집중도가 가장 높았습니다."),
("08:31","오전에 연구 시간을 확보합니다","하루 계획 제안",0,"가설 정리 90분을 확보하고, 회의 뒤에는 증빙 정리부터 시작합니다."),
("10:20","집중하고 있다면, 조용히","집중 보호",2,"새로운 충돌이 없어 알림을 보내지 않았습니다."),
("14:40","회의가 40분 길어졌습니다","일정 충돌",3,"증빙 정리와 분석 시간이 회의와 겹칩니다. 사용자는 피로 4점을 보고했습니다."),
("14:41","15분 쉬고도 마감을 지킵니다","오후 변경안",3,"분석을 15시 40분에 시작하면 18시 마감까지 50분이 남습니다."),
("14:42","거절한 제안은 다시 묻지 않습니다","거절 후 재수신",5,"같은 상황을 한 번 더 입력해도 기존 계획을 유지합니다."),
("A / B","어떤 사람에게는 첫 5분이 중요합니다","같은 일정 · 다른 안내",6,"착수 도움을 선호하는 사람에게만 작은 첫 행동을 덧붙입니다."),
("16:00","불가능한 일정은 숨기지 않습니다","별도 마감 시나리오",9,"14시 40분부터 16시까지는 80분뿐입니다. 90분 분석은 미배정으로 남깁니다.")]
def frame(i):
    global draw
    img=Image.new("RGB",(1280,720),"#F1F5F2");draw=ImageDraw.Draw(img)
    tm,title,sub,idx,cap=scenes[i]
    r=R[idx]
    box(0,0,1280,78,K,0)
    text(50,23,"CogShield",29,W)
    text(258,29,"PERSONAL  AGENT    /    DAILY  REPLAY",16,"#A7DED1")
    text(878,26,"합성 데이터   ·   오프라인 규칙 실행",19,W)
    text(50,116,title,39)
    text(1080,117,tm,36,G)
    box(50,204,730,372,W)
    box(802,204,428,372,K)
    text(83,233,sub,23,G)
    text(834,237,"EVENT   %02d  /  08"%(i+1),17,"#97DBCF")
    if i==0:
        data=baseline(fixture())
        for j,(_,v) in enumerate(data.items()):
            x=90+j*36
            for k,col in enumerate([G,"#F0A078"]):
                h=int(v[k]*36)
                box(x+14*k,496-h,11,h,col,5)
            if j%4==0:text(x,515,str(9+j//2)+"시",16,M)
        text(536,236,"집중",17,G);text(622,236,"피로",17,A)
    elif i in (1,3,4,7):
        rows=R[0]["plan"]["blocks"] if i==3 else r["plan"]["blocks"]
        for j,(a,b,name) in enumerate(rows):
            y=281+j*54
            hot=(i==3 and j>=3)
            box(80,y,665,46,"#FCEDE5" if hot else P if name=="휴식" else "#F3F6F5",9)
            text(98,y+11,clock(a)+" – "+clock(b),20,M)
            text(320,y+10,name,21,A if hot else K)
            if hot:text(626,y+12,"충돌",18,A)
        if i==7:text(88,482,"미배정     분석 코드 작성  ·  90분",24,A)
    elif i==6:
        for j,(lab,rec) in enumerate([("착수 지원 선호",R[3]),("자율성 선호",r)]):
            y=290+j*130
            box(80,y,665,113,P if not j else "#F1F4F3")
            text(103,y+19,lab,19,G)
            text(103,y+59,rec["first_step"] or "15:40  분석 코드 작성",21)
    else:
        text(85,302,"DM   0건",58,G)
        text(88,406,r["reason"],23)
        text(88,488,"계획 버전   %d    →    %d"%(r["version_before"],r["version_after"]),20,M)
    lines=[
        ["집중 중앙값  5 / 5","피로 중앙값  1 / 5","09:30 – 11:00"],
        ["가설 정리   90분","휴식   15분","사용자가 계획을 승인했습니다."],
        ["집중  5 / 5","피로  1 / 5","새 일정 충돌 없음"],
        ["회의 종료   14:00 → 14:40","집중  2 / 5    피로  4 / 5","기존 분석 시작   14:30"],
        ["휴식   14:40 – 14:55","분석 시작   15:40","분석 종료   17:10"],
        ["변경 제안 거절","동일 이벤트 재수신","추가 알림 없음"],
        ["동일한 업무와 마감","동일한 집중도와 피로도","도움 선호만 변경"],
        ["마감   18:00 → 16:00","가용 시간   80분","필요 시간   90분"]][i]
    for j,l in enumerate(lines):text(834,292+j*57,l,22,W)
    text(834,503,("APPLIED" if i==1 else r["decision"]),25,"#98E3C2")
    text(52,620,cap,25)
    text(52,671,"COGSHIELD    /    2026 LANGCHAIN PERSONAL AGENT HACKATHON",14,M)
    return img
if __name__=="__main__":
    p=subprocess.Popen([FF,"-v","error","-y","-f","rawvideo","-pix_fmt","rgb24","-s","1280x720","-r","10","-i","-","-c:v","libx264","-threads","4","-preset","veryfast","-crf","17","-pix_fmt","yuv420p","-movflags","+faststart","../CogShield_Demo.mp4"],stdin=subprocess.PIPE)
    preview=Image.new("RGB",(960,1080))
    for i in range(8):
        img=frame(i)
        preview.paste(img.resize((480,270)),(480*(i%2),270*(i//2)))
        for f in range(70):
            out=img.copy()
            ImageDraw.Draw(out).rectangle((0,712,int((70*i+f+1)*1280/560),719),fill=G)
            p.stdin.write(out.tobytes())
    p.stdin.close()
    Path("../../work").mkdir(exist_ok=True)
    preview.save("../../work/preview.png")
    assert p.wait()==0
