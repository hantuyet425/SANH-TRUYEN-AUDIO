"""Reproducible original Vietnamese long-form benchmark. Production worker is unchanged."""
from __future__ import annotations

import argparse
import asyncio
import difflib
import hashlib
import json
import re
import time
import unicodedata
from pathlib import Path

from worker import run_job as worker

VOICES = ("piper-hoaimy", "piper-namminh", "vi-VN-HoaiMyNeural", "vi-VN-NamMinhNeural")
RATE = 1.25

# Each section ends with a unique spoken marker; all source prose is original.
SCENES = [
    ("Ngôi làng bên dòng sông", "Lâm", "Mai", "bến sông", [
        ("chiếc đèn lồng đỏ", "Một người bán hàng đang có ý định dọn quầy trước khi cơn mưa tới."),
        ("cánh cửa gỗ sồi", "Họ nhìn thấy một chiếc thuyền nhỏ buộc bên chiếc cầu đã cũ."),
        ("bản đồ trong túi áo", "Người giữ bến kể lại câu chuyện về con đường dẫn qua cánh đồng lau."),
        ("con chim trên mái nhà", "Một em bé chạy tới nhờ hai người chuyển giỏ trái cây sang bên kia."),
        ("hạt mưa trên lá sen", "Bầu trời chợt tối lại, những đám mây trôi qua ngọn đồi phía xa."),
        ("khăn tay màu xanh", "Hai người tìm được một mái hiên đủ rộng để ngồi chờ cơn mưa tạnh."),
    ]),
    ("Con đường qua rừng sâu", "Minh", "An", "khu rừng", [
        ("chiếc cầu đá nhỏ", "Tiếng suối reo vọng lên từ một thung lũng mà họ chưa từng nhìn thấy."),
        ("bông hoa màu tím", "Một con sóc nhảy xuống gần lối đi rồi biến mất sau bụi dương xỉ."),
        ("vết chân bên bờ suối", "Cô phát hiện một tấm biển chỉ đường phủ đầy rêu xanh."),
        ("cành thông bên cửa", "Họ tìm thấy một căn chòi vắng có chiếc bàn phủ lớp bụi mỏng."),
        ("ánh trăng trên hồ", "Gió thổi qua những ngọn cây mang theo mùi đất ẩm và hoa dại."),
        ("tiếng sáo giữa rừng", "Người bạn đi trước dừng lại để nghe một âm thanh xa xăm."),
    ]),
    ("Thị trấn lúc chiều tà", "Hải", "Linh", "quảng trường", [
        ("chén trà thơm ngát", "Một người thợ thủ công mở cửa xưởng và nhiệt tình chào khách."),
        ("quyển sách bìa nâu", "Bên trong cửa tiệm có nhiều đồ vật nhỏ được xếp ngay ngắn."),
        ("chiếc đồng hồ bạc", "Tiếng chuông vang lên từ tháp cao, báo hiệu chợ chiều sắp đóng."),
        ("tấm vải màu vàng", "Người đi đường lần lượt dừng lại trước gian hàng bán bánh nóng."),
        ("bức thư trong hộp", "Hai người trò chuyện với một cụ già từng đi qua rất nhiều vùng đất."),
        ("hàng cây trước phố", "Ánh đèn dần xuất hiện trên các ô cửa khi trời bắt đầu tối."),
    ]),
    ("Chuyến trở về", "Tuấn", "Hương", "chân núi", [
        ("ngọn nến trên bàn", "Sau một đêm nghỉ ngơi, họ thức dậy và nhìn thấy trời quang đãng."),
        ("giỏ táo chín mọng", "Người chủ nhà tặng hai người một ít thức ăn dùng trên đường."),
        ("con đường lát sỏi", "Họ tạm biệt những người bạn mới rồi men theo sườn núi đi xuống."),
        ("vầng mây cuối trời", "Một đàn chim bay qua khiến cả hai dừng chân nhìn lên bầu trời."),
        ("mùi hương của lúa", "Từ xa, những ngôi nhà quen thuộc đã hiện ra sau hàng cây."),
        ("chiếc ghế cạnh cửa sổ", "Cuối cùng họ trở về nhà và kể cho mọi người nghe chuyện chuyến đi."),
    ]),
]
TEMPLATES = (
    "{event} {a} chăm chú quan sát khung cảnh quanh {place}. {b} khẽ nhắc rằng cả hai còn nhiều việc phải làm trước khi trời tối. Không ai muốn bỏ lỡ một chi tiết có ích, vì thế họ dừng chân một lát, nhìn kỹ mọi thứ trước mặt và bàn bạc xem nên đi tiếp theo hướng nào. Sau một hồi suy nghĩ, họ đều đồng ý rằng điều quan trọng nhất là giữ bình tĩnh, giúp đỡ những người trên đường và không vội vàng đưa ra kết luận. {a} mở cuốn sổ, kiểm tra những điều đã ghi từ sáng. Lúc ấy, mọi chuyện dường như dễ hiểu hơn nhiều. {b} nhìn bạn rồi mỉm cười. Trước khi rời đi, họ đọc rõ dấu mốc này: {marker}.",
    "{a} và {b} bước đi chậm rãi gần {place}. {event} Câu chuyện khiến cả hai suy nghĩ khá lâu. {a} muốn hỏi thêm vài điều, nhưng {b} đề nghị trước hết hãy lắng nghe cho hết. Những người xung quanh vẫn bận rộn với công việc của mình, còn hai người tranh thủ ghi lại từng thông tin quan trọng. Phía xa có tiếng nói chuyện hòa lẫn với tiếng gió. Họ nhận ra rằng một chuyến đi không chỉ có đích đến mà còn có những điều bất ngờ xuất hiện dọc đường. Vì vậy, cả hai quyết định ở lại thêm một lát rồi mới tiếp tục. {a} đọc câu ghi chú cuối đoạn: {marker}.",
    "Khi đến gần {place}, {b} bất chợt quay sang gọi {a}. {event} Hai người không nói gì ngay mà đứng yên quan sát. Một lúc sau, {a} đưa ra một nhận xét khiến bạn đồng hành bật cười. Không khí trở nên nhẹ nhàng hơn. Họ chia nhau những công việc nhỏ, chuẩn bị thêm nước uống và cất lại những vật dụng cần thiết. Dù con đường phía trước còn dài, cả hai đều cảm thấy an tâm vì đã hiểu rõ nơi mình đang đứng. {b} nói rằng những kỷ niệm bình dị đôi khi còn quý giá hơn một món đồ đắt tiền. Họ thống nhất ghi thêm một dấu mốc để không quên chuyện vừa xảy ra: {marker}.",
)
CHAPTERS = []
MARKERS = []
for idx, (title, a, b, place, scenes) in enumerate(SCENES, 1):
    paragraphs = []
    for section, (marker, event) in enumerate(scenes):
        paragraphs.append(TEMPLATES[(idx + section) % len(TEMPLATES)].format(
            a=a, b=b, place=place, event=event, marker=marker))
        MARKERS.append({"chapter": idx, "section": section + 1, "phrase": marker})
    CHAPTERS.append(f"Chương {idx}: {title}\n" + "\n\n".join(paragraphs))
TEXT = "\n\n".join(CHAPTERS)


def payload(voice):
    return {"voice": voice, "rate": RATE, "text": TEXT}


def groups(voice):
    return worker.build_group_audio_plan(TEXT, worker.chapters_per_group_for_voice(voice))[1]


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def synth(voice, index, output):
    output.mkdir(parents=True, exist_ok=True)
    texts = groups(voice)
    assert 1 <= index <= len(texts)
    start = time.time()
    tick = time.monotonic()
    info = asyncio.run(worker.create_audio_segment(payload(voice), output, index))
    elapsed = time.monotonic() - tick
    end = time.time()
    path = output / info["file"]
    duration = worker.validate_edge_mp3(path)  # decode entire MP3; never re-encode the delivered file
    expected = texts[index - 1]
    assert info["characters"] == len(expected) and duration > 0
    result = {"voice": voice, "group": index, "characters": len(expected), "text_sha256": sha(expected),
              "synthesis_seconds": round(elapsed, 3), "start": start, "end": end,
              "audio_seconds": round(duration, 3), "bytes": path.stat().st_size}
    dump(output / f"group-{index:03d}.json", result)
    print("LONG_GROUP_RESULT " + json.dumps(result, ensure_ascii=False), flush=True)


def merge(voice, source, output):
    output.mkdir(parents=True, exist_ok=True)
    texts = groups(voice)
    rows = [json.loads((source / f"group-{index:03d}.json").read_text(encoding="utf-8"))
            for index in range(1, len(texts) + 1)]
    for index, row in enumerate(rows, 1):
        assert row["voice"] == voice and row["group"] == index
        assert row["characters"] == len(texts[index - 1]) and row["text_sha256"] == sha(texts[index - 1])
    tick = time.monotonic()
    info = worker.merge_audio_segments(payload(voice), source, output)
    merge_seconds = time.monotonic() - tick
    duration = worker.validate_edge_mp3(output / "au1.mp3")
    expected_duration = sum(r["audio_seconds"] for r in rows)
    assert info["chapters"] == len(CHAPTERS) and info["segments"] == len(texts)
    assert abs(duration - expected_duration) <= max(1.0, 0.2 * len(texts)), (duration, expected_duration)
    result = {"voice": voice, "rate": RATE, "source_characters": len(TEXT), "source_sha256": sha(TEXT),
              "chapters": info["chapters"], "groups": len(texts), "audio_seconds": round(duration, 3),
              "sum_group_audio_seconds": round(expected_duration, 3),
              "synthesis_wall_seconds": round(max(r["end"] for r in rows) - min(r["start"] for r in rows), 3),
              "sum_group_synthesis_seconds": round(sum(r["synthesis_seconds"] for r in rows), 3),
              "merge_seconds": round(merge_seconds, 3),
              "group_times": [r["synthesis_seconds"] for r in rows]}
    dump(output / "benchmark.json", result)
    (output / "source.txt").write_text(TEXT, encoding="utf-8")
    print("LONG_BENCHMARK_RESULT " + json.dumps(result, ensure_ascii=False), flush=True)


def words(s):
    s = unicodedata.normalize("NFKD", s.lower()).replace("đ", "d")
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.findall(r"[a-z0-9]+", s)


def asr(voice, source, output):
    from faster_whisper import WhisperModel
    output.mkdir(parents=True, exist_ok=True)
    model = WhisperModel("small", device="cpu", compute_type="int8", cpu_threads=4)
    segments, _ = model.transcribe(str(source / "au1.mp3"), language="vi", beam_size=1,
                                   vad_filter=True, condition_on_previous_text=False)
    transcription = " ".join(segment.text.strip() for segment in segments)
    (output / "transcript.txt").write_text(transcription, encoding="utf-8")
    heard = words(transcription)
    expected = words(worker.piper_input(" ".join(groups(voice))))
    match = difflib.SequenceMatcher(None, expected, heard, autojunk=False)
    matches = sum(block.size for block in match.get_matching_blocks())
    gaps = [i2 - i1 for tag, i1, i2, _, _ in match.get_opcodes() if tag in {"delete", "replace"}]
    marker_results = []
    search_from = 0
    for marker in MARKERS:
        target = words(marker["phrase"])
        best_score, best_pos = 0.0, search_from
        # Fuzzy match each unique marker in source order, allowing ASR token substitutions.
        for pos in range(search_from, len(heard)):
            candidate = heard[pos:pos + len(target)]
            score = difflib.SequenceMatcher(None, target, candidate, autojunk=False).ratio()
            if score > best_score:
                best_score, best_pos = score, pos
            if score == 1.0:
                break
        found = best_score >= 0.8
        if found:
            search_from = best_pos + len(target)
        marker_results.append({**marker, "found": found, "similarity": round(best_score, 3)})
    result = {"voice": voice, "markers_found_in_order": sum(m["found"] for m in marker_results),
              "markers_expected": len(MARKERS), "approx_word_match_recall": round(matches / len(expected), 4),
              "longest_unmatched_expected_word_run": max(gaps, default=0),
              "missing_or_misrecognized_markers": [m for m in marker_results if not m["found"]]}
    dump(output / "asr.json", result)
    print("LONG_ASR_RESULT " + json.dumps(result, ensure_ascii=False), flush=True)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=["synth", "merge", "asr"])
    p.add_argument("--voice", choices=VOICES, required=True)
    p.add_argument("--group", type=int)
    p.add_argument("--source", type=Path)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    if a.mode == "synth":
        synth(a.voice, a.group, a.output)
    elif a.mode == "merge":
        merge(a.voice, a.source, a.output)
    else:
        asr(a.voice, a.source, a.output)


if __name__ == "__main__":
    main()
