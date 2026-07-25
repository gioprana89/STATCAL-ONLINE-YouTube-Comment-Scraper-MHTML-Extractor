from __future__ import annotations

import re
from datetime import datetime
from email import policy
from email.parser import BytesParser
from email.utils import parsedate_to_datetime
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import parse_qs, urlparse

import pandas as pd
from bs4 import BeautifulSoup, Tag
from dateutil import parser as date_parser
from dateutil.relativedelta import relativedelta


SPACE_RE = re.compile(r"\s+")
URL_RE = re.compile(r"https?://\S+", flags=re.IGNORECASE)
HASHTAG_RE = re.compile(r"(?<!\w)#[\w\-]+", flags=re.UNICODE)
MENTION_RE = re.compile(r"(?<!\w)@[\w.\-]+", flags=re.UNICODE)


COMMENT_COLUMNS = [
    "row_number",
    "comment_id",
    "parent_comment_id",
    "comment_type",
    "author_name",
    "author_channel_id",
    "author_channel_url",
    "author_avatar_url",
    "published_time_text",
    "published_at",
    "published_year",
    "published_month",
    "published_day",
    "date_is_derived",
    "is_edited",
    "comment_text",
    "word_count",
    "character_count",
    "like_count_text",
    "like_count",
    "reply_count_text",
    "reply_count",
    "is_pinned",
    "is_channel_owner",
    "is_member",
    "is_creator_hearted",
    "has_translation_option",
    "contains_url",
    "hashtag_count",
    "mention_count",
    "paid_comment_label",
    "comment_url",
    "source_mode",
    "source_file",
    "source_url",
    "video_id",
    "video_title",
    "channel_name",
]


def normalize_space(value: Any) -> str:
    if value is None:
        return ""
    return SPACE_RE.sub(" ", str(value)).strip()


def text_of(node: Optional[Tag], separator: str = " ") -> str:
    if node is None:
        return ""
    return normalize_space(node.get_text(separator, strip=True))


def attr_of(node: Optional[Tag], name: str) -> str:
    if node is None:
        return ""
    return normalize_space(node.get(name, ""))


def parse_compact_count(value: Any) -> Optional[int]:
    """Convert values such as 1.2K, 3M, 2 rb, and 4,500 to integers."""
    text = normalize_space(value).lower()
    if not text:
        return None

    text = text.replace("likes", "").replace("like", "")
    text = text.replace("replies", "").replace("reply", "")
    text = text.replace("comments", "").replace("comment", "")
    text = text.replace("views", "").replace("view", "")
    text = text.replace("orang", "").strip()

    multiplier = 1
    suffix_map = {
        "k": 1_000,
        "rb": 1_000,
        "ribu": 1_000,
        "m": 1_000_000,
        "jt": 1_000_000,
        "juta": 1_000_000,
        "b": 1_000_000_000,
        "miliar": 1_000_000_000,
    }

    suffix_match = re.search(r"([a-z]+)\s*$", text)
    if suffix_match:
        suffix = suffix_match.group(1)
        multiplier = suffix_map.get(suffix, 1)
        text = text[: suffix_match.start()].strip()

    match = re.search(r"[-+]?\d[\d.,]*", text)
    if not match:
        return None

    number_text = match.group(0)
    if multiplier > 1:
        # Compact counts use a decimal point or comma before the suffix.
        number_text = number_text.replace(",", ".")
        try:
            return int(round(float(number_text) * multiplier))
        except ValueError:
            return None

    # For full counts, punctuation is normally a thousands separator.
    digits = re.sub(r"[^0-9-]", "", number_text)
    try:
        return int(digits)
    except (TypeError, ValueError):
        return None


def extract_video_id(url: str) -> str:
    value = normalize_space(url)
    if not value:
        return ""
    parsed = urlparse(value)
    host = parsed.netloc.lower()
    if "youtu.be" in host:
        return parsed.path.strip("/").split("/")[0]
    if "youtube.com" in host:
        if parsed.path == "/watch":
            return parse_qs(parsed.query).get("v", [""])[0]
        for prefix in ("/shorts/", "/live/", "/embed/"):
            if parsed.path.startswith(prefix):
                return parsed.path[len(prefix):].split("/")[0]
    match = re.search(r"(?:v=|youtu\.be/|shorts/|live/|embed/)([A-Za-z0-9_-]{6,})", value)
    return match.group(1) if match else ""


def _clean_relative_time_text(value: str) -> str:
    text = normalize_space(value).lower()
    text = re.sub(r"\((?:edited|diedit)\)", "", text, flags=re.IGNORECASE)
    return normalize_space(text)


def approximate_date_from_text(value: str, reference: Optional[datetime]) -> Tuple[Optional[datetime], bool]:
    """Convert a displayed relative date to an approximate calendar date."""
    if not value:
        return None, False

    raw = normalize_space(value)
    cleaned = _clean_relative_time_text(raw)
    ref = reference or datetime.now().astimezone()

    if cleaned in {"just now", "now", "baru saja", "sekarang"}:
        return ref, True
    if cleaned in {"yesterday", "kemarin"}:
        return ref - relativedelta(days=1), True

    patterns = [
        (r"(\d+)\s*(?:second|seconds|detik)\s*(?:ago|yang lalu)?", "seconds"),
        (r"(\d+)\s*(?:minute|minutes|menit)\s*(?:ago|yang lalu)?", "minutes"),
        (r"(\d+)\s*(?:hour|hours|jam)\s*(?:ago|yang lalu)?", "hours"),
        (r"(\d+)\s*(?:day|days|hari)\s*(?:ago|yang lalu)?", "days"),
        (r"(\d+)\s*(?:week|weeks|minggu)\s*(?:ago|yang lalu)?", "weeks"),
        (r"(\d+)\s*(?:month|months|bulan)\s*(?:ago|yang lalu)?", "months"),
        (r"(\d+)\s*(?:year|years|tahun)\s*(?:ago|yang lalu)?", "years"),
    ]
    for pattern, unit in patterns:
        match = re.search(pattern, cleaned, flags=re.IGNORECASE)
        if match:
            amount = int(match.group(1))
            return ref - relativedelta(**{unit: amount}), True

    try:
        parsed = date_parser.parse(raw, fuzzy=True)
        return parsed, False
    except (ValueError, TypeError, OverflowError):
        return None, False


def _parse_message(file_bytes: bytes):
    return BytesParser(policy=policy.default).parsebytes(file_bytes)


def read_mhtml(file_bytes: bytes) -> Tuple[str, Dict[str, str], str]:
    message = _parse_message(file_bytes)
    html_part = None
    for part in message.walk():
        if part.get_content_type() == "text/html":
            html_part = part
            break
    if html_part is None:
        raise ValueError("The uploaded archive does not contain a text/html document.")

    payload = html_part.get_payload(decode=True)
    if not payload:
        raise ValueError("The HTML section in the MHTML file is empty.")

    charset = html_part.get_content_charset() or "utf-8"
    html = payload.decode(charset, errors="replace")
    headers = {
        "Subject": normalize_space(message.get("Subject", "")),
        "Date": normalize_space(message.get("Date", "")),
        "Snapshot-Content-Location": normalize_space(message.get("Snapshot-Content-Location", "")),
        "Content-Location": normalize_space(html_part.get("Content-Location", "")),
    }
    source_url = headers["Snapshot-Content-Location"] or headers["Content-Location"]
    return html, headers, source_url


def _meta_content(soup: BeautifulSoup, **attrs: str) -> str:
    tag = soup.find("meta", attrs=attrs)
    return attr_of(tag, "content")


def _find_capture_datetime(headers: Dict[str, str]) -> Optional[datetime]:
    value = headers.get("Date", "")
    if not value:
        return None
    try:
        return parsedate_to_datetime(value)
    except (TypeError, ValueError, OverflowError):
        return None


def _extract_comment_id(comment_url: str) -> str:
    if not comment_url:
        return ""
    parsed = urlparse(comment_url)
    return parse_qs(parsed.query).get("lc", [""])[0]


def _extract_author_channel_id(author_url: str, author_name: str) -> str:
    parsed = urlparse(author_url)
    path = parsed.path.strip("/")
    if path.startswith("channel/"):
        return path.split("/", 1)[1]
    if path.startswith("@"):
        return path
    if author_name.startswith("@"):
        return author_name
    return ""


def _node_has_content(node: Optional[Tag]) -> bool:
    if node is None:
        return False
    if text_of(node):
        return True
    return node.find(True) is not None


def _extract_reply_count(thread: Tag) -> Tuple[str, Optional[int]]:
    candidates = thread.select("#replies ytd-button-renderer, #replies button, #replies span")
    for node in candidates:
        value = text_of(node)
        if re.search(r"\b(?:reply|replies|balasan)\b", value, flags=re.IGNORECASE):
            return value, parse_compact_count(value)
    return "", 0


def _extract_comment_record(
    view: Tag,
    thread: Tag,
    parent_comment_id: str,
    comment_type: str,
    capture_dt: Optional[datetime],
    metadata: Dict[str, Any],
    filename: str,
) -> Dict[str, Any]:
    author_node = view.select_one("#author-text")
    author_name = text_of(author_node)
    author_url = attr_of(author_node, "href")
    avatar_url = attr_of(view.select_one("#author-thumbnail img"), "src")

    published_node = view.select_one("#published-time-text a") or view.select_one("#published-time-text")
    published_text = text_of(published_node)
    comment_url = attr_of(published_node, "href")
    comment_id = _extract_comment_id(comment_url)

    content_node = view.select_one("#content-text")
    comment_text = text_of(content_node, separator="\n")

    likes_node = view.select_one("#vote-count-middle") or view.select_one("#vote-count-left")
    like_text = text_of(likes_node)
    if not like_text:
        like_link = view.select_one("#like-button a[aria-label]")
        aria = attr_of(like_link, "aria-label")
        match = re.search(r"along with\s+([\d.,KMB]+)", aria, flags=re.IGNORECASE)
        if match:
            like_text = match.group(1)

    if comment_type == "Top-level comment":
        reply_text, reply_count = _extract_reply_count(thread)
    else:
        reply_text, reply_count = "", 0

    published_at, derived = approximate_date_from_text(published_text, capture_dt)
    published_timestamp = pd.Timestamp(published_at) if published_at else pd.NaT

    author_badge = view.select_one("#author-comment-badge")
    sponsor_badge = view.select_one("#sponsor-comment-badge")
    pinned_badge = view.select_one("#pinned-comment-badge")
    creator_heart = view.select_one("#creator-heart")

    translate_text = " ".join(
        text_of(node) for node in view.select(".translate-button, tp-yt-paper-button")
    ).lower()

    record = {
        "comment_id": comment_id,
        "parent_comment_id": parent_comment_id if comment_type == "Reply" else "",
        "comment_type": comment_type,
        "author_name": author_name,
        "author_channel_id": _extract_author_channel_id(author_url, author_name),
        "author_channel_url": author_url,
        "author_avatar_url": avatar_url,
        "published_time_text": published_text,
        "published_at": published_timestamp,
        "published_year": published_timestamp.year if pd.notna(published_timestamp) else pd.NA,
        "published_month": published_timestamp.month if pd.notna(published_timestamp) else pd.NA,
        "published_day": published_timestamp.day if pd.notna(published_timestamp) else pd.NA,
        "date_is_derived": bool(derived) if published_at else False,
        "is_edited": bool(re.search(r"edited|diedit", published_text, flags=re.IGNORECASE)),
        "comment_text": comment_text,
        "word_count": len(comment_text.split()) if comment_text else 0,
        "character_count": len(comment_text),
        "like_count_text": like_text,
        "like_count": parse_compact_count(like_text) or 0,
        "reply_count_text": reply_text,
        "reply_count": reply_count or 0,
        "is_pinned": _node_has_content(pinned_badge),
        "is_channel_owner": _node_has_content(author_badge),
        "is_member": _node_has_content(sponsor_badge),
        "is_creator_hearted": _node_has_content(creator_heart),
        "has_translation_option": "translate" in translate_text or "terjemah" in translate_text,
        "contains_url": bool(URL_RE.search(comment_text)),
        "hashtag_count": len(HASHTAG_RE.findall(comment_text)),
        "mention_count": len(MENTION_RE.findall(comment_text)),
        "paid_comment_label": "",
        "comment_url": comment_url,
        "source_mode": "Uploaded MHTML",
        "source_file": filename,
        "source_url": metadata.get("Source URL", ""),
        "video_id": metadata.get("Video ID", ""),
        "video_title": metadata.get("Video Title", ""),
        "channel_name": metadata.get("Channel Name", ""),
    }
    return record


def extract_mhtml_comments(
    file_bytes: bytes,
    filename: str,
    include_top_level: bool = True,
    include_replies: bool = True,
    remove_duplicates: bool = True,
) -> Tuple[pd.DataFrame, Dict[str, Any], Dict[str, Any]]:
    html, headers, source_url = read_mhtml(file_bytes)
    soup = BeautifulSoup(html, "lxml")
    capture_dt = _find_capture_datetime(headers)

    video_title = (
        _meta_content(soup, property="og:title")
        or _meta_content(soup, name="title")
        or (text_of(soup.title) if soup.title else headers.get("Subject", ""))
    )
    channel_node = (
        soup.select_one("ytd-watch-metadata #channel-name a")
        or soup.select_one("#owner #channel-name a")
        or soup.select_one("ytd-channel-name a")
    )
    channel_name = text_of(channel_node)
    channel_url = attr_of(channel_node, "href")

    info_spans = [text_of(node) for node in soup.select("ytd-watch-info-text #info span")]
    view_text = next((x for x in info_spans if re.search(r"view|tayangan", x, re.I)), "")
    displayed_age = next(
        (x for x in info_spans if re.search(r"ago|yang lalu|premiered|streamed", x, re.I)),
        "",
    )
    comments_count_text = text_of(soup.select_one("ytd-comments-header-renderer #count"))
    description = text_of(soup.select_one("#description-inline-expander"), separator="\n")
    publication_date = _meta_content(soup, itemprop="datePublished")
    thumbnail_url = _meta_content(soup, property="og:image")
    canonical_url = _meta_content(soup, property="og:url") or source_url
    video_id = extract_video_id(canonical_url)

    metadata: Dict[str, Any] = {
        "Video Title": video_title,
        "Video ID": video_id,
        "Channel Name": channel_name,
        "Channel URL": channel_url,
        "Video Publication Date": publication_date,
        "Displayed View Count": view_text,
        "Parsed View Count": parse_compact_count(view_text),
        "Displayed Video Age": displayed_age,
        "Displayed Comment Count": comments_count_text,
        "Parsed Displayed Comment Count": parse_compact_count(comments_count_text),
        "Video Description": description,
        "Thumbnail URL": thumbnail_url,
        "Source URL": canonical_url or source_url,
        "MHTML Capture Date": capture_dt.isoformat() if capture_dt else headers.get("Date", ""),
        "Source File": filename,
    }

    records: List[Dict[str, Any]] = []
    threads = soup.select("ytd-comment-thread-renderer")

    for thread in threads:
        container = thread.find("div", id="comment-container", recursive=False)
        top_view = container.find("ytd-comment-view-model", recursive=False) if container else None
        if top_view is None:
            top_view = thread.select_one("ytd-comment-view-model, ytd-comment-renderer")

        parent_id = ""
        if top_view is not None:
            top_record = _extract_comment_record(
                top_view, thread, "", "Top-level comment", capture_dt, metadata, filename
            )
            parent_id = top_record.get("comment_id", "")
            if include_top_level:
                records.append(top_record)

        if include_replies:
            reply_views = thread.select("#replies ytd-comment-view-model, #replies ytd-comment-renderer")
            for reply_view in reply_views:
                records.append(
                    _extract_comment_record(
                        reply_view,
                        thread,
                        parent_id,
                        "Reply",
                        capture_dt,
                        metadata,
                        filename,
                    )
                )

    # Fallback for future layouts that store comments outside thread wrappers.
    if not records:
        for view in soup.select("ytd-comment-view-model, ytd-comment-renderer"):
            dummy_thread = view
            records.append(
                _extract_comment_record(
                    view,
                    dummy_thread,
                    "",
                    "Top-level comment",
                    capture_dt,
                    metadata,
                    filename,
                )
            )

    df = pd.DataFrame(records)
    if df.empty:
        df = pd.DataFrame(columns=[c for c in COMMENT_COLUMNS if c != "row_number"])
    else:
        if remove_duplicates:
            if df["comment_id"].fillna("").ne("").any():
                known = df[df["comment_id"].fillna("").ne("")].drop_duplicates(
                    subset=["comment_id"], keep="first"
                )
                unknown = df[df["comment_id"].fillna("").eq("")].drop_duplicates(
                    subset=["author_name", "published_time_text", "comment_text"], keep="first"
                )
                df = pd.concat([known, unknown], ignore_index=True)
            else:
                df = df.drop_duplicates(
                    subset=["author_name", "published_time_text", "comment_text"], keep="first"
                )

        df = df.reset_index(drop=True)
        df.insert(0, "row_number", range(1, len(df) + 1))
        for col in COMMENT_COLUMNS:
            if col not in df.columns:
                df[col] = ""
        df = df[COMMENT_COLUMNS]
        for col in ("published_year", "published_month", "published_day"):
            df[col] = pd.to_numeric(df[col], errors="coerce").astype("Int64")

    metadata["Comment Records Extracted"] = int(len(df))
    metadata["Top-level Comments Extracted"] = int(
        (df.get("comment_type") == "Top-level comment").sum() if not df.empty else 0
    )
    metadata["Replies Extracted"] = int((df.get("comment_type") == "Reply").sum() if not df.empty else 0)

    diagnostics = {
        "HTML Size (characters)": len(html),
        "Comment Thread Elements Found": len(threads),
        "Comment Records Extracted": len(df),
        "Comments with IDs": int(df["comment_id"].fillna("").ne("").sum()) if not df.empty else 0,
        "Comments with Likes": int((pd.to_numeric(df["like_count"], errors="coerce") > 0).sum()) if not df.empty else 0,
        "Comments with Displayed Replies": int((pd.to_numeric(df["reply_count"], errors="coerce") > 0).sum()) if not df.empty else 0,
        "Capture Date Available": capture_dt is not None,
    }
    return df, metadata, diagnostics


def normalize_live_comments(
    comments: Iterable[Dict[str, Any]],
    video_url: str,
    video_metadata: Optional[Dict[str, Any]] = None,
) -> pd.DataFrame:
    metadata = video_metadata or {}
    video_id = extract_video_id(video_url)
    rows: List[Dict[str, Any]] = []

    for item in comments:
        cid = normalize_space(item.get("cid"))
        is_reply = bool(item.get("reply"))
        published_at = pd.NaT
        if item.get("time_parsed") is not None:
            try:
                published_at = pd.to_datetime(float(item["time_parsed"]), unit="s", utc=True)
            except (TypeError, ValueError, OverflowError):
                published_at = pd.NaT

        comment_text = normalize_space(item.get("text"))
        author_name = normalize_space(item.get("author"))
        channel_id = normalize_space(item.get("channel"))
        like_text = normalize_space(item.get("votes"))
        reply_count_raw = item.get("replies", 0)
        reply_count_text = normalize_space(reply_count_raw)

        rows.append(
            {
                "comment_id": cid,
                "parent_comment_id": cid.split(".", 1)[0] if is_reply and "." in cid else "",
                "comment_type": "Reply" if is_reply else "Top-level comment",
                "author_name": author_name,
                "author_channel_id": channel_id,
                "author_channel_url": f"https://www.youtube.com/channel/{channel_id}" if channel_id else "",
                "author_avatar_url": normalize_space(item.get("photo")),
                "published_time_text": normalize_space(item.get("time")),
                "published_at": published_at,
                "published_year": published_at.year if pd.notna(published_at) else pd.NA,
                "published_month": published_at.month if pd.notna(published_at) else pd.NA,
                "published_day": published_at.day if pd.notna(published_at) else pd.NA,
                "date_is_derived": False,
                "is_edited": bool(re.search(r"edited|diedit", normalize_space(item.get("time")), re.I)),
                "comment_text": comment_text,
                "word_count": len(comment_text.split()) if comment_text else 0,
                "character_count": len(comment_text),
                "like_count_text": like_text,
                "like_count": parse_compact_count(like_text) or 0,
                "reply_count_text": reply_count_text,
                "reply_count": parse_compact_count(reply_count_raw) or 0,
                "is_pinned": False,
                "is_channel_owner": False,
                "is_member": False,
                "is_creator_hearted": bool(item.get("heart")),
                "has_translation_option": False,
                "contains_url": bool(URL_RE.search(comment_text)),
                "hashtag_count": len(HASHTAG_RE.findall(comment_text)),
                "mention_count": len(MENTION_RE.findall(comment_text)),
                "paid_comment_label": normalize_space(item.get("paid")),
                "comment_url": f"https://www.youtube.com/watch?v={video_id}&lc={cid}" if video_id and cid else "",
                "source_mode": "Live YouTube URL",
                "source_file": "",
                "source_url": video_url,
                "video_id": video_id,
                "video_title": normalize_space(metadata.get("title")),
                "channel_name": normalize_space(metadata.get("author_name")),
            }
        )

    df = pd.DataFrame(rows)
    if df.empty:
        return pd.DataFrame(columns=COMMENT_COLUMNS)
    df.insert(0, "row_number", range(1, len(df) + 1))
    for col in COMMENT_COLUMNS:
        if col not in df.columns:
            df[col] = ""
    return df[COMMENT_COLUMNS]
