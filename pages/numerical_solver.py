"""Numerical Solver — step-by-step layout prototype."""

import streamlit as st

from services.tutor_service import get_sample_numerical_solution

SAMPLE_PROBLEM = (
    "A car accelerates uniformly from rest at 2 m/s² for 5 seconds. "
    "Find its final velocity and total distance covered."
)

st.title("🧮 Numerical Solver")
st.caption("Structured step-by-step problem solving (placeholder output for now).")

with st.container(border=True):
    subject = st.selectbox("Subject", ["Physics", "Mathematics", "Engineering", "Chemistry"])

    if "numerical_input" not in st.session_state:
        st.session_state.numerical_input = ""

    if st.button("Load Sample Problem"):
        st.session_state.numerical_input = SAMPLE_PROBLEM

    problem_text = st.text_area(
        "Enter your numerical problem",
        key="numerical_input",
        placeholder="Paste or type a numerical question here...",
        height=120,
    )

    solve_clicked = st.button("Show Step-by-Step Solution (Demo)", type="primary")

if solve_clicked:
    if not problem_text.strip():
        st.warning("Please enter a problem or click **Load Sample Problem** first.")
    else:
        solution = get_sample_numerical_solution(problem_text.strip(), subject)
        st.divider()
        st.subheader("Step-by-Step Breakdown (Placeholder)")

        col1, col2 = st.columns(2)
        with col1:
            with st.container(border=True):
                st.markdown("#### 1. Given")
                for item in solution["given"]:
                    st.markdown(f"- {item}")
        with col2:
            with st.container(border=True):
                st.markdown("#### 2. Formula")
                st.code(solution["formula"], language="text")

        with st.container(border=True):
            st.markdown("#### 3. Steps")
            for step_no, step in enumerate(solution["steps"], start=1):
                st.markdown(f"**Step {step_no}:** {step}")

        st.success(f"**4. Final Answer:** {solution['answer']}")
