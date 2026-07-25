from __future__ import annotations

import re
from datetime import datetime
from io import BytesIO
from itertools import islice
from pathlib import Path
from typing import Any, Dict, List, Tuple
from urllib.parse import quote_plus

import matplotlib.pyplot as plt
import pandas as pd
import requests
import streamlit as st
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from youtube_extractor import (
    COMMENT_COLUMNS,
    extract_mhtml_comments,
    extract_video_id,
    normalize_live_comments,
    parse_compact_count,
)


st.set_page_config(
    page_title="STATCAL ONLINE - YouTube Comment Scraper & MHTML Extractor",
    page_icon="▶️",
    layout="wide",
)

APP_NAME = "STATCAL ONLINE"
APP_TITLE = "YouTube Comment Scraper & MHTML Extractor"
APP_UPDATED = "Last updated on July 25, 2026"
WEBSITE_URL = "https://statcal.com/"
LOGO_PATH = Path("logo_statcal.png")
BRAND_COLOR = "1F4E79"
LIGHT_BLUE = "D9EAF7"

st.markdown(
    """
    <style>
      .block-container {padding-top: 1.25rem; padding-bottom: 2.5rem;}
      .statcal-card {
        border: 1px solid #d9e2f3;
        border-radius: 14px;
        padding: 1rem 1.15rem;
        background: linear-gradient(135deg, #f8fbff, #ffffff);
        margin-bottom: 0.9rem;
        box-shadow: 0 4px 14px rgba(31, 78, 121, 0.06);
      }
      .small-note {font-size: .88rem; color: #536273;}
      div[data-testid="stMetric"] {
        background: #f8fbff;
        border: 1px solid #d9e2f3;
        padding: 0.7rem;
        border-radius: 12px;
      }
    </style>
    """,
    unsafe_allow_html=True,
)


def safe_streamlit_image(path: Path, width: int = 210) -> None:
    try:
        st.image(str(path), width=width)
    except Exception:
        st.markdown("### STATCAL")


def safe_filename(value: str, fallback: str = "youtube_comments") -> str:
    value = re.sub(r"[^A-Za-z0-9_-]+", "_", str(value or "").strip())
    value = re.sub(r"_+", "_", value).strip("_")
    return value[:100] or fallback


def arrow_safe_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    output = df.copy()
    for col in output.columns:
        if pd.api.types.is_datetime64_any_dtype(output[col]):
            output[col] = output[col].dt.strftime("%Y-%m-%d %H:%M:%S")
        elif output[col].dtype == "object":
            output[col] = output[col].fillna("").astype(str)
    return output


def sanitize_excel_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    """Prepare a DataFrame for Excel export.

    Excel does not support timezone-aware datetime values. This helper removes
    timezone information while preserving the displayed local clock time. It
    also strips control characters rejected by openpyxl. The conversion is
    applied to both dedicated datetime columns and datetime objects stored in
    object columns.
    """
    output = df.copy()
    illegal_chars = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F]")

    def clean_cell(value):
        if value is None or value is pd.NaT:
            return value

        if isinstance(value, pd.Timestamp):
            if pd.isna(value):
                return pd.NaT
            if value.tzinfo is not None:
                return value.tz_localize(None)
            return value

        if isinstance(value, datetime):
            if value.tzinfo is not None:
                return value.replace(tzinfo=None)
            return value

        if isinstance(value, str):
            return illegal_chars.sub("", value)

        return value

    for col in output.columns:
        dtype = output[col].dtype

        # Native pandas timezone-aware datetime column.
        if isinstance(dtype, pd.DatetimeTZDtype):
            output[col] = output[col].dt.tz_localize(None)

        # Naive datetime columns are already supported by Excel.
        elif pd.api.types.is_datetime64_any_dtype(dtype):
            continue

        # Object columns may contain strings, Python datetimes, or Timestamps.
        elif dtype == "object":
            output[col] = output[col].map(clean_cell)

    return output


@st.cache_data(ttl=3600, max_entries=20, show_spinner=False)
def extract_mhtml_cached(
    file_bytes: bytes,
    filename: str,
    include_top_level: bool,
    include_replies: bool,
    remove_duplicates: bool,
):
    return extract_mhtml_comments(
        file_bytes=file_bytes,
        filename=filename,
        include_top_level=include_top_level,
        include_replies=include_replies,
        remove_duplicates=remove_duplicates,
    )


@st.cache_data(ttl=1800, max_entries=20, show_spinner=False)
def fetch_oembed_metadata(video_url: str) -> Dict[str, Any]:
    endpoint = "https://www.youtube.com/oembed"
    response = requests.get(
        endpoint,
        params={"url": video_url, "format": "json"},
        timeout=25,
        headers={"User-Agent": "Mozilla/5.0"},
    )
    response.raise_for_status()
    return response.json()


@st.cache_data(ttl=1800, max_entries=10, show_spinner=False)
def scrape_live_comments_cached(
    video_url: str,
    target_count: int,
    sort_name: str,
    language: str,
    include_replies: bool,
) -> Tuple[pd.DataFrame, Dict[str, Any], Dict[str, Any]]:
    try:
        from youtube_comment_downloader import (
            SORT_BY_POPULAR,
            SORT_BY_RECENT,
            YoutubeCommentDownloader,
        )
    except ImportError as exc:
        raise RuntimeError(
            "The youtube-comment-downloader package is not installed. Run pip install -r requirements.txt."
        ) from exc

    sort_value = SORT_BY_POPULAR if sort_name == "Popular" else SORT_BY_RECENT
    downloader = YoutubeCommentDownloader()
    generator = downloader.get_comments_from_url(
        video_url,
        sort_by=sort_value,
        language=(language.strip() or None),
        sleep=0.1,
    )

    collected: List[Dict[str, Any]] = []
    scanned = 0
    scan_limit = max(target_count * 8, target_count + 250)
    for item in islice(generator, scan_limit):
        scanned += 1
        if include_replies or not bool(item.get("reply")):
            collected.append(item)
        if len(collected) >= target_count:
            break

    try:
        oembed = fetch_oembed_metadata(video_url)
    except Exception:
        oembed = {}

    df = normalize_live_comments(collected, video_url, oembed)
    video_id = extract_video_id(video_url)
    metadata = {
        "Video Title": oembed.get("title", ""),
        "Video ID": video_id,
        "Channel Name": oembed.get("author_name", ""),
        "Channel URL": oembed.get("author_url", ""),
        "Thumbnail URL": oembed.get("thumbnail_url", ""),
        "Source URL": video_url,
        "Extraction Mode": "Live YouTube URL",
        "Comment Sort": sort_name,
        "Language": language,
        "Requested Comment Count": int(target_count),
        "Comment Records Extracted": int(len(df)),
        "Extracted At": datetime.now().astimezone().isoformat(),
    }
    diagnostics = {
        "Comments Scanned": int(scanned),
        "Comments Retained": int(len(df)),
        "Top-level Comments": int((df["comment_type"] == "Top-level comment").sum()) if not df.empty else 0,
        "Replies": int((df["comment_type"] == "Reply").sum()) if not df.empty else 0,
        "Stop Reason": "Target reached" if len(df) >= target_count else "No additional comments were returned",
    }
    return df, metadata, diagnostics


@st.cache_data(ttl=3600, max_entries=30)
def build_summary_tables(df: pd.DataFrame) -> Dict[str, pd.DataFrame]:
    total = len(df)
    if total == 0:
        empty = pd.DataFrame(columns=["Category", "Frequency", "Percentage (%)"])
        return {
            "comment_type": empty,
            "like_group": empty,
            "top_authors": empty,
            "year": empty,
            "top_liked": pd.DataFrame(),
            "length_summary": pd.DataFrame(),
        }

    type_dist = (
        df["comment_type"]
        .fillna("Unknown")
        .value_counts()
        .rename_axis("Comment Type")
        .reset_index(name="Frequency")
    )
    type_dist["Percentage (%)"] = (type_dist["Frequency"] / total * 100).round(2)

    likes = pd.to_numeric(df["like_count"], errors="coerce").fillna(0)
    like_group = pd.cut(
        likes,
        bins=[-1, 0, 9, 99, 999, float("inf")],
        labels=["0", "1-9", "10-99", "100-999", "1,000+"],
    )
    like_dist = (
        like_group.value_counts(sort=False)
        .rename_axis("Like Group")
        .reset_index(name="Frequency")
    )
    like_dist["Percentage (%)"] = (like_dist["Frequency"] / total * 100).round(2)

    authors = df["author_name"].fillna("").replace("", "Unknown")
    top_authors = (
        authors.value_counts()
        .head(20)
        .rename_axis("Author")
        .reset_index(name="Comment Frequency")
    )
    top_authors["Percentage (%)"] = (top_authors["Comment Frequency"] / total * 100).round(2)

    years = pd.to_numeric(df["published_year"], errors="coerce").dropna().astype(int)
    if years.empty:
        year_dist = pd.DataFrame(columns=["Year", "Frequency", "Percentage (%)"])
    else:
        year_dist = years.value_counts().sort_index().rename_axis("Year").reset_index(name="Frequency")
        year_dist["Percentage (%)"] = (year_dist["Frequency"] / total * 100).round(2)

    top_liked_cols = [
        "row_number",
        "author_name",
        "comment_type",
        "published_time_text",
        "like_count",
        "reply_count",
        "comment_text",
        "comment_url",
    ]
    top_liked = (
        df.assign(_likes=likes)
        .sort_values(["_likes", "reply_count"], ascending=[False, False])
        .head(20)[top_liked_cols]
        .reset_index(drop=True)
    )

    word_counts = pd.to_numeric(df["word_count"], errors="coerce").fillna(0)
    char_counts = pd.to_numeric(df["character_count"], errors="coerce").fillna(0)
    length_summary = pd.DataFrame(
        {
            "Statistic": ["Count", "Mean", "Median", "Minimum", "Maximum", "Standard Deviation"],
            "Word Count": [
                len(word_counts),
                word_counts.mean(),
                word_counts.median(),
                word_counts.min(),
                word_counts.max(),
                word_counts.std(ddof=1),
            ],
            "Character Count": [
                len(char_counts),
                char_counts.mean(),
                char_counts.median(),
                char_counts.min(),
                char_counts.max(),
                char_counts.std(ddof=1),
            ],
        }
    ).round(2)

    return {
        "comment_type": type_dist,
        "like_group": like_dist,
        "top_authors": top_authors,
        "year": year_dist,
        "top_liked": top_liked,
        "length_summary": length_summary,
    }


def create_bar_chart(table: pd.DataFrame, category: str, value: str, title: str, xlabel: str) -> plt.Figure:
    fig, ax = plt.subplots(figsize=(10, 5.4))
    labels = table[category].astype(str).tolist()
    values = pd.to_numeric(table[value], errors="coerce").fillna(0).tolist()
    bars = ax.bar(labels, values, color="#1F4E79", edgecolor="white")
    ax.set_title(title, fontsize=14, fontweight="bold", pad=14)
    ax.set_xlabel(xlabel)
    ax.set_ylabel(value)
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    ax.set_axisbelow(True)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    for bar, val in zip(bars, values):
        ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height(), f"{int(val):,}", ha="center", va="bottom", fontsize=9)
    fig.tight_layout()
    return fig


def style_workbook(workbook) -> None:
    header_fill = PatternFill(start_color=BRAND_COLOR, end_color=BRAND_COLOR, fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)
    thin_border = Border(
        left=Side(style="thin", color="D9E2F3"),
        right=Side(style="thin", color="D9E2F3"),
        top=Side(style="thin", color="D9E2F3"),
        bottom=Side(style="thin", color="D9E2F3"),
    )

    for ws in workbook.worksheets:
        ws.freeze_panes = "A2"
        if ws.max_row >= 1 and ws.max_column >= 1:
            ws.auto_filter.ref = ws.dimensions
        for cell in ws[1]:
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            cell.border = thin_border
        for row in ws.iter_rows(min_row=2):
            for cell in row:
                cell.alignment = Alignment(vertical="top", wrap_text=True)
                cell.border = thin_border
        for col_idx in range(1, ws.max_column + 1):
            letter = get_column_letter(col_idx)
            max_len = 0
            for cell in ws[letter]:
                if cell.value is not None:
                    max_len = max(max_len, len(str(cell.value)))
            width = min(max(max_len + 2, 12), 48)
            header = str(ws.cell(row=1, column=col_idx).value or "").lower()
            if "comment_text" in header or "description" in header:
                width = 55
            elif "url" in header:
                width = 42
            ws.column_dimensions[letter].width = width


def create_excel_bytes(
    df: pd.DataFrame,
    metadata: Dict[str, Any],
    settings: Dict[str, Any],
    diagnostics: Dict[str, Any],
    summaries: Dict[str, pd.DataFrame],
) -> bytes:
    output = BytesIO()
    rows = []
    for source in (metadata, settings, diagnostics):
        for key, value in source.items():
            rows.append({"Item": key, "Value": value})
    metadata_df = pd.DataFrame(rows)

    data_dictionary = pd.DataFrame(
        [
            ["comment_id", "YouTube comment identifier when available."],
            ["parent_comment_id", "Top-level comment ID associated with a reply."],
            ["comment_type", "Top-level comment or reply."],
            ["author_name", "Displayed YouTube author name or handle."],
            ["published_time_text", "Date or relative time displayed by YouTube."],
            ["published_at", "Parsed or approximate calendar date."],
            ["date_is_derived", "True when the date was estimated from relative time and MHTML capture date."],
            ["comment_text", "Text contained in the extracted comment card."],
            ["like_count", "Normalized integer count of displayed likes."],
            ["reply_count", "Displayed number of replies for a top-level comment."],
            ["is_creator_hearted", "Whether the creator-heart indicator was detected."],
            ["source_mode", "Uploaded MHTML or live YouTube URL."],
        ],
        columns=["Column", "Description"],
    )

    export_df = sanitize_excel_dataframe(df)
    with pd.ExcelWriter(output, engine="openpyxl", datetime_format="yyyy-mm-dd hh:mm:ss") as writer:
        sanitize_excel_dataframe(metadata_df).to_excel(
            writer, sheet_name="Metadata", index=False
        )
        export_df.to_excel(writer, sheet_name="Comment Data", index=False)
        sanitize_excel_dataframe(summaries["comment_type"]).to_excel(
            writer, sheet_name="Comment Type", index=False
        )
        sanitize_excel_dataframe(summaries["like_group"]).to_excel(
            writer, sheet_name="Like Groups", index=False
        )
        sanitize_excel_dataframe(summaries["top_authors"]).to_excel(
            writer, sheet_name="Top Authors", index=False
        )
        sanitize_excel_dataframe(summaries["year"]).to_excel(
            writer, sheet_name="Year Distribution", index=False
        )
        sanitize_excel_dataframe(summaries["top_liked"]).to_excel(
            writer, sheet_name="Top Liked Comments", index=False
        )
        sanitize_excel_dataframe(summaries["length_summary"]).to_excel(
            writer, sheet_name="Comment Length", index=False
        )
        sanitize_excel_dataframe(data_dictionary).to_excel(
            writer, sheet_name="Data Dictionary", index=False
        )
        style_workbook(writer.book)
    output.seek(0)
    return output.getvalue()


for key, default in {
    "comments_df": pd.DataFrame(columns=COMMENT_COLUMNS),
    "video_metadata": {},
    "extraction_settings": {},
    "diagnostics": {},
}.items():
    if key not in st.session_state:
        st.session_state[key] = default


header_left, header_right = st.columns([1, 4])
with header_left:
    safe_streamlit_image(LOGO_PATH)
with header_right:
    st.title(APP_NAME)
    st.subheader(APP_TITLE)
    st.caption(
        "Extract YouTube comments from a live video URL or from a locally saved MHTML archive, inspect the dataset, summarize engagement, and export the results to Excel or CSV."
    )

st.markdown(f"**Website:** [{WEBSITE_URL}]({WEBSITE_URL})  \n**{APP_UPDATED}**\n\n---")

extract_tab, preview_tab, summary_tab, download_tab, guide_tab = st.tabs(
    [
        "1. Extract Comments",
        "2. Dataset Preview",
        "3. Summary & Charts",
        "4. Download Data",
        "5. User Guide",
    ]
)

with extract_tab:
    st.subheader("YouTube Comment Extraction")
    st.markdown(
        '<div class="statcal-card"><b>Recommended workflow:</b> use an uploaded MHTML archive for reproducible extraction of the comments visibly stored in the saved page. Live URL extraction is also available as a best-effort option.</div>',
        unsafe_allow_html=True,
    )

    source_mode = st.radio(
        "Choose the extraction source",
        ["Upload YouTube MHTML", "Live YouTube URL (best effort)"],
        horizontal=True,
    )

    if source_mode == "Upload YouTube MHTML":
        with st.form("mhtml_form"):
            uploaded_file = st.file_uploader(
                "Upload a YouTube webpage archive",
                type=["mhtml", "mht"],
                help="Save the YouTube page in Chrome or Edge as Webpage, Single File.",
            )
            c1, c2, c3 = st.columns(3)
            with c1:
                include_top = st.checkbox("Include top-level comments", value=True)
            with c2:
                include_replies = st.checkbox("Include loaded replies", value=True)
            with c3:
                remove_duplicates = st.checkbox("Remove duplicate records", value=True)
            run_mhtml = st.form_submit_button("Extract Comments from MHTML", use_container_width=True)

        if run_mhtml:
            if uploaded_file is None:
                st.warning("Please upload an .mhtml or .mht file.")
            elif not include_top and not include_replies:
                st.warning("Select at least one comment type.")
            else:
                try:
                    with st.spinner("Reading the MHTML archive and extracting YouTube comment cards..."):
                        df, metadata, diagnostics = extract_mhtml_cached(
                            uploaded_file.getvalue(),
                            uploaded_file.name,
                            include_top,
                            include_replies,
                            remove_duplicates,
                        )
                    st.session_state.comments_df = df
                    st.session_state.video_metadata = metadata
                    st.session_state.diagnostics = diagnostics
                    st.session_state.extraction_settings = {
                        "Extraction Source": "Uploaded YouTube MHTML",
                        "Include Top-level Comments": include_top,
                        "Include Loaded Replies": include_replies,
                        "Remove Duplicates": remove_duplicates,
                        "Processed At": datetime.now().astimezone().isoformat(),
                    }
                    if df.empty:
                        st.warning(
                            "No comment cards were detected. Make sure the comments were loaded before the page was saved."
                        )
                    else:
                        st.success(f"Extraction completed. {len(df):,} comment records were retained.")
                except Exception as exc:
                    st.error(f"MHTML extraction failed: {exc}")

    else:
        with st.form("live_form"):
            video_url = st.text_input(
                "YouTube video URL",
                value="https://www.youtube.com/watch?v=LmPbV47e7lU",
            )
            c1, c2, c3, c4 = st.columns(4)
            with c1:
                target_count = st.number_input(
                    "Target comment records", min_value=1, max_value=100_000, value=500, step=100
                )
            with c2:
                sort_name = st.selectbox("Comment sorting", ["Popular", "Recent"])
            with c3:
                language = st.text_input("YouTube interface language", value="en", max_chars=10)
            with c4:
                include_live_replies = st.checkbox("Include replies", value=True)
            run_live = st.form_submit_button("Scrape Comments from Live URL", use_container_width=True)

        if run_live:
            if not extract_video_id(video_url):
                st.warning("Enter a valid YouTube watch, Shorts, live, embed, or youtu.be URL.")
            else:
                try:
                    with st.spinner("Requesting YouTube comments. Large targets may take several minutes..."):
                        df, metadata, diagnostics = scrape_live_comments_cached(
                            video_url,
                            int(target_count),
                            sort_name,
                            language,
                            include_live_replies,
                        )
                    st.session_state.comments_df = df
                    st.session_state.video_metadata = metadata
                    st.session_state.diagnostics = diagnostics
                    st.session_state.extraction_settings = {
                        "Extraction Source": "Live YouTube URL",
                        "Target Comment Records": int(target_count),
                        "Comment Sort": sort_name,
                        "Language": language,
                        "Include Replies": include_live_replies,
                    }
                    if df.empty:
                        st.warning("No comments were returned. The video may have comments disabled or YouTube may have changed its response structure.")
                    else:
                        st.success(f"Live extraction completed. {len(df):,} records were retained.")
                except Exception as exc:
                    st.error(f"Live extraction failed: {exc}")

    if st.button("Clear Current Dataset"):
        st.session_state.comments_df = pd.DataFrame(columns=COMMENT_COLUMNS)
        st.session_state.video_metadata = {}
        st.session_state.extraction_settings = {}
        st.session_state.diagnostics = {}
        st.success("The current dataset has been cleared.")

    if st.session_state.video_metadata:
        st.markdown("---")
        meta = st.session_state.video_metadata
        info_left, info_right = st.columns([1, 4])
        with info_left:
            thumb = meta.get("Thumbnail URL", "")
            if thumb:
                st.image(thumb, use_container_width=True)
        with info_right:
            st.markdown(f"### {meta.get('Video Title') or 'YouTube Video'}")
            st.write(f"**Video ID:** {meta.get('Video ID', '')}")
            st.write(f"**Channel:** {meta.get('Channel Name', '')}")
            if meta.get("Source URL"):
                st.write(f"**Source URL:** {meta.get('Source URL')}")

        df = st.session_state.comments_df
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Extracted Records", f"{len(df):,}")
        m2.metric("Top-level Comments", f"{int((df['comment_type'] == 'Top-level comment').sum()) if not df.empty else 0:,}")
        m3.metric("Replies", f"{int((df['comment_type'] == 'Reply').sum()) if not df.empty else 0:,}")
        m4.metric("Total Displayed Likes", f"{int(pd.to_numeric(df.get('like_count'), errors='coerce').fillna(0).sum()) if not df.empty else 0:,}")
        with st.expander("Extraction diagnostics", expanded=False):
            st.dataframe(pd.DataFrame(st.session_state.diagnostics.items(), columns=["Item", "Value"]), use_container_width=True)

with preview_tab:
    st.subheader("Extracted YouTube Comment Dataset")
    df = st.session_state.comments_df
    if df.empty:
        st.info("No data are available. Run an extraction in the first tab.")
    else:
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Records", f"{len(df):,}")
        c2.metric("Unique Authors", f"{df['author_name'].nunique(dropna=True):,}")
        c3.metric("Average Word Count", f"{pd.to_numeric(df['word_count'], errors='coerce').mean():.2f}")
        c4.metric("Maximum Likes", f"{int(pd.to_numeric(df['like_count'], errors='coerce').max()):,}")

        f1, f2, f3, f4 = st.columns([2.2, 1.2, 1.2, 1.2])
        with f1:
            keyword = st.text_input("Search author or comment text", value="")
        with f2:
            type_options = ["All"] + sorted(df["comment_type"].dropna().astype(str).unique().tolist())
            selected_type = st.selectbox("Comment type", type_options)
        with f3:
            min_likes = st.number_input("Minimum likes", min_value=0, value=0, step=1)
        with f4:
            show_rows = st.number_input("Maximum rows", min_value=10, max_value=5_000, value=min(200, max(10, len(df))), step=10)

        filtered = df.copy()
        if keyword.strip():
            mask = (
                filtered["author_name"].fillna("").astype(str).str.contains(keyword, case=False, regex=False)
                | filtered["comment_text"].fillna("").astype(str).str.contains(keyword, case=False, regex=False)
            )
            filtered = filtered[mask]
        if selected_type != "All":
            filtered = filtered[filtered["comment_type"] == selected_type]
        filtered = filtered[pd.to_numeric(filtered["like_count"], errors="coerce").fillna(0) >= int(min_likes)]

        st.caption(f"Displaying {min(len(filtered), int(show_rows)):,} of {len(filtered):,} filtered records.")
        st.dataframe(arrow_safe_dataframe(filtered.head(int(show_rows))), use_container_width=True, height=620)

        with st.expander("Column information", expanded=False):
            info = pd.DataFrame(
                {
                    "Column": df.columns,
                    "Data Type": [str(df[col].dtype) for col in df.columns],
                    "Missing Values": [int(df[col].isna().sum()) for col in df.columns],
                }
            )
            st.dataframe(info, use_container_width=True)

with summary_tab:
    st.subheader("Comment Summary and Engagement Charts")
    df = st.session_state.comments_df
    if df.empty:
        st.info("No data are available. Run an extraction in the first tab.")
    else:
        summaries = build_summary_tables(df)
        s1, s2, s3, s4, s5 = st.tabs(
            ["Comment Type", "Like Groups", "Top Authors", "Year Distribution", "Top Liked Comments"]
        )

        with s1:
            left, right = st.columns([1, 1.5])
            with left:
                st.dataframe(summaries["comment_type"], use_container_width=True)
            with right:
                fig = create_bar_chart(summaries["comment_type"], "Comment Type", "Frequency", "Distribution of YouTube Comment Types", "Comment Type")
                st.pyplot(fig)
                plt.close(fig)

        with s2:
            left, right = st.columns([1, 1.5])
            with left:
                st.dataframe(summaries["like_group"], use_container_width=True)
            with right:
                fig = create_bar_chart(summaries["like_group"], "Like Group", "Frequency", "Distribution of Displayed Comment Likes", "Like Group")
                st.pyplot(fig)
                plt.close(fig)

        with s3:
            st.dataframe(summaries["top_authors"], use_container_width=True)
            if not summaries["top_authors"].empty:
                plot_table = summaries["top_authors"].head(10).sort_values("Comment Frequency")
                fig, ax = plt.subplots(figsize=(10, 6))
                bars = ax.barh(plot_table["Author"].astype(str), plot_table["Comment Frequency"], color="#1F4E79")
                ax.set_title("Top Authors by Extracted Comment Frequency", fontsize=14, fontweight="bold")
                ax.set_xlabel("Comment Frequency")
                ax.grid(axis="x", linestyle="--", alpha=0.35)
                ax.set_axisbelow(True)
                for bar, val in zip(bars, plot_table["Comment Frequency"]):
                    ax.text(bar.get_width(), bar.get_y() + bar.get_height()/2, f" {int(val)}", va="center")
                fig.tight_layout()
                st.pyplot(fig)
                plt.close(fig)

        with s4:
            if summaries["year"].empty:
                st.info("No calendar-year values could be derived from the extracted comments.")
            else:
                left, right = st.columns([1, 1.5])
                with left:
                    st.dataframe(summaries["year"], use_container_width=True)
                with right:
                    fig = create_bar_chart(summaries["year"], "Year", "Frequency", "Distribution of Extracted Comments by Approximate Year", "Year")
                    st.pyplot(fig)
                    plt.close(fig)

        with s5:
            st.dataframe(arrow_safe_dataframe(summaries["top_liked"]), use_container_width=True, height=600)
            st.markdown("#### Comment-Length Summary")
            st.dataframe(summaries["length_summary"], use_container_width=True)

with download_tab:
    st.subheader("Download YouTube Comment Data")
    df = st.session_state.comments_df
    if df.empty:
        st.info("No data are available for download.")
    else:
        summaries = build_summary_tables(df)
        excel_bytes = create_excel_bytes(
            df,
            st.session_state.video_metadata,
            st.session_state.extraction_settings,
            st.session_state.diagnostics,
            summaries,
        )
        video_id = st.session_state.video_metadata.get("Video ID", "")
        title = st.session_state.video_metadata.get("Video Title", "")
        stem = safe_filename(video_id or title or "youtube_comments")

        st.markdown(
            """
            The Excel workbook contains metadata, complete comment data, comment-type distribution,
            like groups, top authors, year distribution, top-liked comments, comment-length statistics,
            and a data dictionary.
            """
        )
        st.download_button(
            "Download YouTube Comment Dataset (.xlsx)",
            data=excel_bytes,
            file_name=f"youtube_comments_{stem}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True,
        )
        csv_bytes = df.to_csv(index=False).encode("utf-8-sig")
        st.download_button(
            "Download Raw Comment Data (.csv)",
            data=csv_bytes,
            file_name=f"youtube_comments_{stem}.csv",
            mime="text/csv",
            use_container_width=True,
        )

with guide_tab:
    st.subheader("User and Desktop Guide")
    st.markdown(
        """
        ### Preparing a reproducible YouTube MHTML archive

        1. Open the required YouTube video in Google Chrome or Microsoft Edge.
        2. Scroll to the comments section and select the required YouTube sorting method.
        3. Continue scrolling until the required comment cards have loaded.
        4. Open **View replies** or **Show more replies** for replies that must be included.
        5. Expand long comments when the full displayed text is required.
        6. Press **Ctrl+S**, select **Webpage, Single File**, and save the page as `.mhtml`.
        7. Upload the archive to this application and click **Extract Comments from MHTML**.

        ### Data fields

        The application attempts to extract the video title, video ID, channel, video URL, publication
        information, displayed view and comment counts, MHTML capture date, comment ID, parent comment ID,
        author, author channel, avatar, displayed publication time, approximate calendar date, comment text,
        likes, replies, pinned/owner/member/creator-heart indicators, URLs, hashtags, mentions, and text length.

        ### Important limitations

        - MHTML mode extracts only comment cards stored in the uploaded archive. It does not automatically contain every comment displayed by YouTube's total count.
        - Replies must be opened and loaded before saving the page, otherwise they may not be present in the archive.
        - Relative dates such as “11 months ago” are converted to approximate dates using the MHTML capture date.
        - Live URL extraction uses a third-party, unofficial downloader and may stop working when YouTube changes its internal response structure.
        - Respect applicable YouTube terms, copyright, privacy, research ethics, and data-protection requirements.

        ### Running the application on Windows

        1. Extract the application ZIP file into a permanent folder.
        2. Double-click **Install and Run.bat** the first time.
        3. For subsequent sessions, double-click **Run App.bat**.
        4. Double-click **Create Desktop Shortcut.bat** to create a desktop shortcut.

        The local application normally opens at `http://localhost:8501`.
        """
    )
