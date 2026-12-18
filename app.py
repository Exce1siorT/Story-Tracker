from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

DATA_PATH = Path(__file__).with_name("Berserk Publication.csv")
ACCENT = "#c65b50"
MUTED = "#8195a9"


def load_data():
    data = pd.read_csv(DATA_PATH, dtype="string", encoding="utf-8-sig")
    data["publication_date"] = pd.to_datetime(data["publication_date"], errors="coerce")
    data["source_row"] = data.index + 1
    data["chapter_label"] = data["chapter"].fillna("Unknown chapter")
    return data


def publication_gaps(dated):
    """Measure intervals in chronological order, retaining source-row context."""
    gaps = dated.sort_values(["publication_date", "source_row"]).copy()
    gaps["previous_date"] = gaps["publication_date"].shift()
    gaps["previous_chapter"] = gaps["chapter_label"].shift()
    gaps["row_difference"] = gaps["source_row"].diff()
    gaps["days"] = (gaps["publication_date"] - gaps["previous_date"]).dt.days
    gaps = gaps.dropna(subset=["days"]).copy()
    gaps["days"] = gaps["days"].astype(int)
    gaps["interval_type"] = gaps["row_difference"].eq(1).map(
        {True: "Adjacent source rows", False: "Incomplete or reordered rows"}
    )
    return gaps


def annual_counts(dated, first_year, last_year):
    years = pd.Index(range(first_year, last_year + 1), name="year")
    counts = dated.groupby(dated["publication_date"].dt.year).size()
    annual = counts.reindex(years, fill_value=0).rename("releases").reset_index()
    annual["rolling_average"] = annual["releases"].rolling(3, min_periods=3).mean()
    annual["cumulative"] = annual["releases"].cumsum()
    return annual


def show_chart(chart, height=270):
    st.altair_chart(chart.properties(height=height).configure_view(stroke=None), width="stretch")


def main():
    st.set_page_config(page_title="Berserk | Publication analytics", page_icon="📊", layout="wide")
    st.title("Berserk publication analytics")
    st.caption("Explore release history, publication cadence, long gaps and dataset completeness.")

    try:
        data = load_data()
    except (OSError, ValueError, KeyError) as error:
        st.error(f"Could not read {DATA_PATH.name}: {error}")
        return

    dated = data.dropna(subset=["publication_date"])
    if dated.empty:
        st.warning("The CSV has no usable publication dates.")
        return

    missing_dates = data["publication_date"].isna().sum()
    first_year = int(dated["publication_date"].dt.year.min())
    last_year = int(dated["publication_date"].dt.year.max())
    st.sidebar.header("Filters")
    if first_year == last_year:
        start_year = end_year = first_year
        st.sidebar.caption(f"Publication year: {first_year}")
    else:
        start_year, end_year = st.sidebar.slider(
            "Publication years", first_year, last_year, (first_year, last_year)
        )
    selected = dated[dated["publication_date"].dt.year.between(start_year, end_year)]
    gaps = publication_gaps(selected)
    annual = annual_counts(selected, start_year, end_year)
    adjacent = gaps[gaps["interval_type"] == "Adjacent source rows"]
    st.sidebar.caption("Year filters apply to dated releases and intervals within the selected years.")
    st.sidebar.divider()
    st.sidebar.metric("Dataset date coverage", f"{len(dated) / len(data):.1%}")
    st.sidebar.caption(f"{missing_dates} of {len(data)} records have no publication date.")

    cards = st.columns(4)
    cards[0].metric("Dated releases", f"{len(selected):,}")
    cards[1].metric("Releases per year", f"{annual['releases'].mean():.1f}")
    cards[2].metric("Median adjacent interval", f"{adjacent['days'].median():g} days" if len(adjacent) else "—")
    cards[3].metric("Longest recorded gap", f"{gaps['days'].max():,} days" if len(gaps) else "—")

    overview, cadence, quality, records = st.tabs(["Overview", "Release cadence", "Data quality", "Records"])

    with overview:
        st.subheader("Releases by year")
        base = alt.Chart(annual).encode(x=alt.X("year:O", title="Year", axis=alt.Axis(labelAngle=-45)))
        bars = base.mark_bar(color=ACCENT, cornerRadiusTopLeft=3, cornerRadiusTopRight=3).encode(
            y=alt.Y("releases:Q", title="Dated releases"), tooltip=["year:O", "releases:Q"]
        )
        trend = base.mark_line(color=MUTED, strokeWidth=2.5).encode(
            y="rolling_average:Q", tooltip=["year:O", alt.Tooltip("rolling_average:Q", format=".1f")]
        )
        show_chart(bars + trend, 320)
        st.caption("Bars show dated releases, including separately listed chapter parts. The line is a trailing three-year average. Years with no dated records appear as zero.")

        if not selected.empty:
            peak = annual.loc[annual["releases"].idxmax()]
            zero_years = annual["releases"].eq(0).sum()
            st.info(f"Peak recorded year: **{int(peak['year'])}** with **{int(peak['releases'])} releases**. "
                    f"{zero_years} selected years have no dated records.")

        left, right = st.columns(2)
        with left:
            st.subheader("Cumulative releases")
            show_chart(alt.Chart(annual).mark_area(color=ACCENT, opacity=0.35, line={"color": ACCENT}).encode(
                x=alt.X("year:Q", title="Year", axis=alt.Axis(format="d"), scale=alt.Scale(zero=False)),
                y=alt.Y("cumulative:Q", title="Cumulative dated releases"),
                tooltip=[alt.Tooltip("year:Q", format="d"), "cumulative:Q"],
            ))
        with right:
            st.subheader("Release months")
            months = selected.assign(month=selected["publication_date"].dt.month)
            month_counts = months.groupby("month").size().reindex(range(1, 13), fill_value=0)
            monthly = month_counts.rename("releases").reset_index()
            monthly["name"] = pd.date_range("2000-01-01", periods=12, freq="MS").strftime("%b")
            show_chart(alt.Chart(monthly).mark_bar(color=ACCENT).encode(
                x=alt.X("name:N", title="Month", sort=monthly["name"].tolist()),
                y=alt.Y("releases:Q", title="Dated releases"),
                tooltip=["name:N", "releases:Q"],
            ))
        st.subheader("Chapter progression")
        show_chart(alt.Chart(selected).mark_circle(color=ACCENT, size=45, opacity=0.8).encode(
            x=alt.X("publication_date:T", title="Publication date"),
            y=alt.Y("source_row:Q", title="Publication record in source order"),
            tooltip=["chapter_label:N", alt.Tooltip("publication_date:T", format="%d %b %Y"), "source_row:Q"],
        ).interactive())

    with cadence:
        st.subheader("Days between recorded releases")
        st.caption("Intervals use consecutive known dates in chronological order. Source-row adjacency marks intervals with no intervening source rows. Missing or out-of-order dates can obscure the actual release cadence.")
        if gaps.empty:
            st.info("Select a period with at least two dated releases to calculate intervals.")
        else:
            interval_types = ["Adjacent source rows", "Incomplete or reordered rows"]
            chosen = st.radio("Intervals to display", ["All recorded intervals", *interval_types], horizontal=True)
            visible = gaps if chosen == "All recorded intervals" else gaps[gaps["interval_type"] == chosen]
            color = alt.Color("interval_type:N", title="Source order", scale=alt.Scale(domain=interval_types, range=[ACCENT, MUTED]))
            show_chart(alt.Chart(visible).mark_circle(size=55, opacity=0.8).encode(
                x=alt.X("publication_date:T", title="Later publication date"),
                y=alt.Y("days:Q", title="Days since previous recorded release"),
                color=color,
                tooltip=["previous_chapter:N", "chapter_label:N", "days:Q", "interval_type:N", alt.Tooltip("publication_date:T", format="%d %b %Y")],
            ).interactive(), 340)
            left, right = st.columns(2)
            with left:
                st.subheader("Interval distribution")
                show_chart(alt.Chart(visible).mark_bar().encode(
                    x=alt.X("days:Q", bin=alt.Bin(maxbins=35), title="Days"),
                    y=alt.Y("count():Q", title="Intervals"), color=color,
                    tooltip=["count():Q", "interval_type:N"],
                ))
            with right:
                st.subheader("Interval length breakdown")
                bands = pd.cut(visible["days"], [-1, 14, 30, 90, 180, 365, float("inf")],
                               labels=["0–14", "15–30", "31–90", "91–180", "181–365", "366+"])
                breakdown = bands.value_counts(sort=False).rename_axis("days_range").reset_index(name="intervals")
                breakdown["days_range"] = breakdown["days_range"].astype(str)
                show_chart(alt.Chart(breakdown).mark_bar(color=ACCENT).encode(
                    x=alt.X("intervals:Q", title="Intervals"),
                    y=alt.Y("days_range:N", title="Days", sort=breakdown["days_range"].tolist()),
                    tooltip=["days_range:N", "intervals:Q"],
                ))
            st.subheader("Longest observed gaps")
            table = visible.nlargest(15, "days")[["previous_chapter", "chapter_label", "previous_date", "publication_date", "days", "interval_type"]]
            st.dataframe(table, hide_index=True, width="stretch", column_config={
                "previous_chapter": "From chapter", "chapter_label": "To chapter",
                "previous_date": st.column_config.DateColumn("From date", format="YYYY-MM-DD"),
                "publication_date": st.column_config.DateColumn("To date", format="YYYY-MM-DD"),
                "days": "Days", "interval_type": "Source order",
            })

    with quality:
        st.subheader("Completeness of the entire CSV")
        stats = st.columns(3)
        stats[0].metric("Source records", len(data))
        stats[1].metric("Missing dates", int(missing_dates))
        stats[2].metric("Missing chapter labels", int(data["chapter"].isna().sum()))
        coverage = data.assign(status=data["publication_date"].notna().map({True: "Dated", False: "Missing date"}))
        show_chart(alt.Chart(coverage).mark_tick(thickness=2, size=36).encode(
            x=alt.X("source_row:Q", title="Record in original CSV order"),
            y=alt.Y("status:N", title=None),
            color=alt.Color("status:N", scale=alt.Scale(domain=["Dated", "Missing date"], range=[MUTED, ACCENT]), legend=None),
            tooltip=["chapter_label:N", "status:N", "source_row:Q"],
        ), 110)
        st.subheader("Date-order anomalies")
        ordered = dated.assign(previous_date=dated["publication_date"].shift(), previous_chapter=dated["chapter_label"].shift())
        anomalies = ordered[ordered["publication_date"] < ordered["previous_date"]]
        if anomalies.empty:
            st.success("No descending dates found in source order.")
        else:
            st.warning("A publication date is earlier than the preceding dated record in chapter order. Check these rows against the source before interpreting nearby gaps.")
            st.dataframe(anomalies[["previous_chapter", "previous_date", "chapter_label", "publication_date"]], hide_index=True, width="stretch")
        st.subheader("Incomplete records")
        incomplete = data[data["chapter"].isna() | data["publication_date"].isna()]
        st.dataframe(incomplete[["source_row", "chapter", "publication_date"]], hide_index=True, width="stretch")

    with records:
        st.subheader("Publication records")
        scope = st.selectbox("Show records", ["Selected years", "All records", "Missing dates"])
        search = st.text_input("Search chapter", placeholder="e.g. 205 or 0-04")
        shown = {"Selected years": selected, "All records": data, "Missing dates": data[data["publication_date"].isna()]}[scope]
        if search.strip():
            shown = shown[shown["chapter_label"].str.contains(search.strip(), case=False, regex=False)]
        st.caption(f"{len(shown):,} matching records")
        st.dataframe(shown[["source_row", "chapter", "publication_date"]], hide_index=True, width="stretch", column_config={
            "source_row": "Record", "chapter": "Chapter", "publication_date": st.column_config.DateColumn("Publication date", format="YYYY-MM-DD"),
        })
        st.download_button("Download matching records", shown[["chapter", "publication_date"]].to_csv(index=False, date_format="%Y-%m-%d"), "publication_records.csv", "text/csv")


if __name__ == "__main__":
    main()
