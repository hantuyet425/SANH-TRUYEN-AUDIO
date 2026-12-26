"""Compare both voices using the actual worker pipeline on one CPU runner."""
from __future__ import annotations
import asyncio
import json
import platform
import subprocess
import tempfile
import time
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from worker.run_job import create_audio_segment, merge_audio_segments, PIPER_VOICE, PIPER_TDV_VOICE

# Independently authored material; no novel, private audio or training transcript.
PARAGRAPHS=[
    "Sáng sớm, ánh nắng xuyên qua rèm cửa. Anh đặt chiếc cốc lên bàn, nhìn những giọt nước còn đọng trên hàng cây ngoài sân. Hôm nay, anh quyết định đi bộ thay vì bắt xe.",
    "Đường phố vẫn còn thưa người. Một cửa hàng vừa mở cửa, mùi cà phê thơm nhẹ hòa vào gió. Anh dừng lại, hỏi người bán hàng xem chuyến xe tiếp theo sẽ khởi hành lúc mấy giờ.",
    "Cô gái khẽ cười rồi đáp: Anh cứ đi thẳng, đến ngã tư thì rẽ phải. Chúng tôi thường đến đó lúc tám giờ sáng. Nếu trời đổ mưa, nhớ tìm chỗ trú trước khi tiếp tục.",
    "Trên đường trở về, anh gặp một người bạn cũ đang mang theo vài cuốn sách. Hai người ngồi xuống chiếc ghế dài, trò chuyện về những dự định cho tuần này và những điều họ chưa kịp làm.",
    "Khi trời xế chiều, những đám mây dần tan. Họ đi ngang qua một công viên nhỏ, nơi tiếng trẻ em chơi đùa vang lên cùng tiếng lá cây. Một ngày bình thường đôi khi cũng đáng để ghi nhớ.",
    "Cuối ngày, anh mở cửa sổ, bật đèn bàn rồi viết lại vài dòng trong sổ tay. Anh muốn ngày mai bắt đầu sớm hơn, dành nhiều thời gian đọc sách và nghỉ ngơi."
]
TEXT="Chương 1: Một buổi sáng\n"+"\n\n".join(PARAGRAPHS)+"\n\nChương 2: Trở về\n"+"\n\n".join(reversed(PARAGRAPHS))
def main():
    rows=[]
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        # Counterbalance voice order across normal and faster read settings.
        for rate,voices in [(1.0,(PIPER_VOICE,PIPER_TDV_VOICE)),(1.25,(PIPER_TDV_VOICE,PIPER_VOICE))]:
            for voice in voices:
                payload={"voice":voice,"rate":rate,"text":TEXT}
                dest=root/f"{voice}-{rate}"
                timer=time.perf_counter()
                summary=asyncio.run(create_audio_segment(payload,dest/"segments",1))
                synth_seconds=time.perf_counter()-timer
                if summary["total_segments"] != 1:
                    raise RuntimeError("Expected identical single chapter group.")
                timer=time.perf_counter()
                result=merge_audio_segments(payload,dest/"segments",dest/"result")
                merge_seconds=time.perf_counter()-timer
                f=dest/"result"/"au1.mp3"
                raw=subprocess.check_output(["ffmpeg","-v","error","-xerror","-i",str(f),"-f","s16le","-ac","1","-ar","22050","-"])
                duration=len(raw)/(22050*2)
                if duration<5:
                    raise RuntimeError("Produced invalid or unexpectedly short audio.")
                if result["voice"]!=voice:
                    raise RuntimeError("Wrong voice returned.")
                row={"voice":voice,"rate":rate,"text_chars":len(TEXT),"audio_seconds":round(duration,3),
                     "synthesis_wall_seconds":round(synth_seconds,3),"merge_wall_seconds":round(merge_seconds,3),
                     "rtf":round(synth_seconds/duration,5),"realtime_multiple":round(duration/synth_seconds,3)}
                rows.append(row);print(json.dumps(row),flush=True)
    out={"platform":platform.platform(),"processor":platform.processor(),"cpu_count":__import__("os").cpu_count(),"rows":rows}
    for r in [1.0,1.25]:
        nh=next(x for x in rows if x["voice"]==PIPER_VOICE and x["rate"]==r)
        tdv=next(x for x in rows if x["voice"]==PIPER_TDV_VOICE and x["rate"]==r)
        out[f"tdv_vs_nh_rate_{r}"]={"synthesis_time_ratio":round(tdv["synthesis_wall_seconds"]/nh["synthesis_wall_seconds"],4),
            "rtf_ratio":round(tdv["rtf"]/nh["rtf"],4)}
    Path("piper-voice-benchmark.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(out,ensure_ascii=False,indent=2),flush=True)
if __name__=="__main__":main()
