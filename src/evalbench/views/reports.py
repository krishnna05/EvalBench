"""Keep downloads in the active session and out of the filesystem."""

import streamlit as st


def download(kind, builder, *args, **kwargs):
    try:
        data = builder(*args, **kwargs)
    except ValueError:
        st.warning("Report unavailable. Check the selection and report size.")
        return
    st.download_button(
        "Download report (JSON)",
        data,
        file_name=f"evalbench-{kind}.json",
        key=f"report_{kind}",
        mime="application/json",
        on_click="ignore",
    )
