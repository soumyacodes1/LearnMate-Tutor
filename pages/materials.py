"""Upload, preview, and manage study materials saved locally."""

import streamlit as st

from services.document_service import (
    delete_material,
    extract_text,
    list_supported_formats,
    save_uploaded_material,
)
from utils.session import sync_study_materials

PREVIEW_CHAR_LIMIT = 3000


@st.cache_data(show_spinner=False)
def _load_cached_text(file_path: str, content_hash: str) -> str:
    """Cache extracted text so reruns stay fast for large documents."""
    _ = content_hash  # Used as part of the cache key.
    return extract_text(file_path)


def _show_notice(status: str, message: str) -> None:
    """Render a status message using the matching Streamlit alert style."""
    if status == "success":
        st.success(message)
    elif status == "warning":
        st.warning(message)
    else:
        st.error(message)


st.title("📚 Study Materials")
st.caption("Upload and organize your notes, slides, and reference documents.")

st.info(
    "Uploaded files are saved permanently inside `data/uploads/` with metadata stored in "
    "`data/materials_metadata.json`. Scanned/image-only PDFs and legacy `.ppt` files are "
    "not supported yet."
)

# Show any notice carried over after a rerun (for example, after deleting a file).
pending_notice = st.session_state.pop("materials_notice", None)
if pending_notice:
    _show_notice(pending_notice[0], pending_notice[1])

# Upload section.
with st.container(border=True):
    st.subheader("Add New Material")
    col1, col2 = st.columns([2, 1])

    with col1:
        uploaded_file = st.file_uploader(
            "Choose a study file",
            type=list_supported_formats(),
            help="Supported formats: PDF, TXT, MD, DOCX, PPTX (legacy .ppt files are not supported yet).",
        )
    with col2:
        subject = st.selectbox(
            "Subject",
            ["Mathematics", "Physics", "Computer Science", "Chemistry", "General"],
        )

    if st.button("Upload & Save Material", type="primary"):
        if uploaded_file is None:
            st.warning("Please choose a file first.")
        else:
            status, message, _ = save_uploaded_material(
                filename=uploaded_file.name,
                file_bytes=uploaded_file.getvalue(),
                subject=subject,
            )
            if status == "success":
                sync_study_materials()
            _show_notice(status, message)

st.divider()

# Keep list in sync with disk metadata while preserving active sample items.
sync_study_materials()

uploaded_items = [item for item in st.session_state.study_materials if not item.get("is_sample")]
sample_items = [item for item in st.session_state.study_materials if item.get("is_sample")]

st.subheader(f"Uploaded Materials ({len(uploaded_items)})")

if not uploaded_items:
    st.info("No study materials uploaded yet. Add a PDF, TXT, MD, DOCX, or PPTX file above.")
else:
    for item in uploaded_items:
        material_id = item["id"]
        with st.container(border=True):
            info_col, action_col = st.columns([4, 1.3])
            with info_col:
                st.markdown(f"**{item['name']}**")
                st.caption(
                    f"Subject: {item['subject']} | Format: {item['file_type']} | "
                    f"Size: {item['size_kb']} KB | Words: {item.get('word_count', 0):,}"
                )
                st.caption(
                    f"Uploaded: {item.get('upload_date', 'Unknown')} | "
                    f"Stored path: `{item.get('file_path', '')}`"
                )
            with action_col:
                if st.session_state.confirm_delete_id == material_id:
                    confirm_col, cancel_col = st.columns(2)
                    with confirm_col:
                        if st.button(
                            "Confirm",
                            key=f"confirm_del_{material_id}",
                            type="primary",
                            use_container_width=True,
                        ):
                            status, message = delete_material(material_id)
                            st.session_state.confirm_delete_id = None
                            st.session_state.materials_notice = (status, message)
                            sync_study_materials()
                            st.rerun()
                    with cancel_col:
                        if st.button(
                            "Cancel",
                            key=f"cancel_del_{material_id}",
                            use_container_width=True,
                        ):
                            st.session_state.confirm_delete_id = None
                            st.rerun()
                else:
                    if st.button(
                        "Remove",
                        key=f"remove_mat_{material_id}",
                        use_container_width=True,
                    ):
                        st.session_state.confirm_delete_id = material_id
                        st.rerun()

            with st.expander("Preview Extracted Text"):
                try:
                    full_text = _load_cached_text(
                        item.get("file_path", ""),
                        item.get("content_hash", ""),
                    )
                    preview = full_text[:PREVIEW_CHAR_LIMIT]
                    st.text_area(
                        "Extracted text preview",
                        value=preview,
                        height=220,
                        disabled=True,
                        key=f"preview_{material_id}",
                        label_visibility="collapsed",
                    )
                    if len(full_text) > PREVIEW_CHAR_LIMIT:
                        st.caption(
                            f"Showing first {PREVIEW_CHAR_LIMIT:,} of {len(full_text):,} characters."
                        )
                except Exception as exc:
                    st.warning(f"Could not preview text: {exc}")

if sample_items:
    st.divider()
    st.subheader(f"Sample Materials ({len(sample_items)})")
    st.caption("Demo items for previewing the UI. These are not saved on disk.")

    for item in sample_items:
        with st.container(border=True):
            info_col, action_col = st.columns([4, 1.3])
            with info_col:
                st.markdown(f"**{item['name']}** · *Sample*")
                st.caption(
                    f"Subject: {item['subject']} | Format: {item['file_type']} | "
                    f"Size: {item['size_kb']} KB"
                )
            with action_col:
                if st.button(
                    "Remove",
                    key=f"remove_sample_{item['name']}",
                    use_container_width=True,
                ):
                    st.session_state.dismissed_samples.append(item["name"])
                    sync_study_materials()
                    st.rerun()
