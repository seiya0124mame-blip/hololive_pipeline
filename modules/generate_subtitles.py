#!/usr/bin/env python3
from pathlib import Path
from typing import List, Dict, Any
from textwrap import wrap

from modules.config import SUBTITLE_DIR
from modules.transcribe_audio import transcribe_clip
from modules.subtitle_dynamic import merge_bilingual, render_ass
from utils.normalizer import apply_common_map

def fmt_srt_timestamp(seconds: float) -> str:
    try:
        sec = float(seconds)
    except Exception:
        sec = 0.0
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = int(sec % 60)
    ms = int((sec - int(sec)) * 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

def _cleanup_text_for_snippet(text: str) -> str:
    cleaned = " ".join(text.replace("\r", " ").replace("\n", " ").split())
    return cleaned.strip()

def _build_snippet_from_entries(entries: List[Dict[str, Any]], max_chars: int = 300) -> str:
    if not entries:
        return ""
    texts: List[str] = []
    total = 0
    for seg in entries:
        t = seg.get("text") or seg.get("message") or ""
        t = str(t).strip()
        if not t:
            continue
        texts.append(t)
        total += len(t)
        if total >= max_chars:
            break
    combined = " ".join(texts)
    cleaned = _cleanup_text_for_snippet(combined)
    if len(cleaned) > max_chars:
        return cleaned[:max_chars].rstrip()
    return cleaned

def _normalize_transcript_output(raw: Any) -> List[Dict[str, Any]]:
    """
    Normalize output from transcribe_clip into a list of
    {'start': float, 'end': float, 'text': str}.
    """
    if not raw:
        return []
    out: List[Dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        start = item.get("start") or item.get("start_time") or item.get("begin") or 0.0
        end = item.get("end") or item.get("end_time") or item.get("stop") or start
        text = item.get("message") or item.get("text") or item.get("transcript") or ""
        try:
            start = float(start)
        except Exception:
            start = 0.0
        try:
            end = float(end)
        except Exception:
            end = start
        out.append({"start": start, "end": end, "text": str(text)})
    return out

def generate_srt_files(video_paths: List[Path]) -> None:
    """
    Transcribe clips (ja/en) and write:
      - SUBTITLE_DIR/<clip_stem>.srt
      - SUBTITLE_DIR/<clip_stem>.ass
      - SUBTITLE_DIR/<clip_stem>.txt
    """
    SUBTITLE_DIR.mkdir(parents=True, exist_ok=True)

    for clip_path in video_paths:
        print(f"Transcribing audio for: {clip_path.name}")

        try:
            raw_ja = transcribe_clip(clip_path, lang="ja")
        except Exception as e:
            print(f"⚠️ transcribe_clip (ja) failed for {clip_path.name}: {e}")
            raw_ja = []

        try:
            raw_en = transcribe_clip(clip_path, lang="en")
        except Exception as e:
            print(f"⚠️ transcribe_clip (en) failed for {clip_path.name}: {e}")
            raw_en = []

        ja_entries = _normalize_transcript_output(raw_ja)
        en_entries = _normalize_transcript_output(raw_en)

        # Apply common_map normalization to each entry text (idempotent), quiet by default
        ja_entries = [
            {"start": e["start"], "end": e["end"], "text": apply_common_map(e.get("text", ""), verbose=False)}
            for e in ja_entries
        ]
        en_entries = [
            {"start": e["start"], "end": e["end"], "text": apply_common_map(e.get("text", ""), verbose=False)}
            for e in en_entries
        ]

        bilingual = merge_bilingual(ja_entries, en_entries)
        print(f"Segments prepared: ja={len(ja_entries)} en={len(en_entries)} bilingual={len(bilingual)} → writing subtitles")

        # SRT output (Japanese only). Skip writing if no ja_entries.
        srt_path = SUBTITLE_DIR / f"{clip_path.stem}.srt"
        try:
            if ja_entries:
                with srt_path.open("w", encoding="utf-8-sig") as f:
                    for i, seg in enumerate(ja_entries, start=1):
                        st = fmt_srt_timestamp(seg["start"])
                        et = fmt_srt_timestamp(seg["end"])

                        max_chars = 28
                        text = (seg.get("text") or "").strip()
                        if not text:
                            wrapped = [""]
                        else:
                            try:
                                wrapped = wrap(text, max_chars) if len(text) > max_chars else [text]
                            except Exception:
                                wrapped = [text]

                        f.write(f"{i}\n")
                        f.write(f"{st} --> {et}\n")
                        f.write("\n".join(wrapped) + "\n\n")
            else:
                # ensure old empty file removed if present
                if srt_path.exists() and srt_path.stat().st_size == 0:
                    try:
                        srt_path.unlink()
                    except Exception:
                        pass
                print(f"⚠️ No Japanese segments for {clip_path.name}; skipping .srt")
        except Exception as e:
            print(f"⚠️ Failed writing SRT for {clip_path.name}: {e}")

        # ASS output (bilingual + styling). Let render_ass decide if nothing to write.
        ass_path = SUBTITLE_DIR / f"{clip_path.stem}.ass"
        try:
            render_ass(bilingual, ass_path)
        except Exception as e:
            print(f"⚠️ Failed writing ASS for {clip_path.name}: {e}")

        # Snippet (plain text for AI). Skip if empty.
        snippet = _build_snippet_from_entries(ja_entries, max_chars=300)
        snippet = apply_common_map(snippet, verbose=False)
        snippet_path = SUBTITLE_DIR / f"{clip_path.stem}.txt"
        try:
            if snippet:
                snippet_path.write_text(snippet, encoding="utf-8-sig")
            else:
                if snippet_path.exists() and snippet_path.stat().st_size == 0:
                    try:
                        snippet_path.unlink()
                    except Exception:
                        pass
                print(f"⚠️ Empty snippet for {clip_path.name}; skipping .txt")
        except Exception as e:
            print(f"⚠️ Failed to write snippet for {clip_path.stem}: {e}")

        print(f"Generated subtitles: {srt_path.name if srt_path.exists() else 'srt_skipped'}, {ass_path.name if ass_path.exists() else 'ass_failed'}, snippet: {snippet_path.name if snippet_path.exists() else 'txt_skipped'}")