"""Tests for EPANET network visualization."""

from typing import Any, cast

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import networkx as nx  # noqa: E402
from matplotlib.collections import PathCollection  # noqa: E402

from hydroforge.wdn.graphs.graph import EPANETNetworkGraph  # noqa: E402
from hydroforge.wdn.visualization import EPANETGraphPlotter  # noqa: E402


def _plotter_with_pipe_graph() -> EPANETGraphPlotter:
    graph = nx.Graph()
    graph.add_node("J1", pos=(0, 0), node_type="JUNCTION")
    graph.add_node("J2", pos=(1, 0), node_type="JUNCTION")
    graph.add_node("J3", pos=(2, 0), node_type="JUNCTION")
    graph.add_edge("J1", "J2", len=10, link_type="PIPE")
    graph.add_edge("J2", "J3", len=20, link_type="PIPE")
    return EPANETGraphPlotter(EPANETNetworkGraph.from_graph(graph))


def _has_gold_scatter_at(ax, xy) -> bool:
    gold = (1.0, 215 / 255, 0.0, 1.0)
    for collection in ax.collections:
        if not isinstance(collection, PathCollection):
            continue
        collection_any = cast(Any, collection)
        offsets = [
            tuple(float(v) for v in offset) for offset in collection_any.get_offsets()
        ]
        if tuple(float(v) for v in xy) not in offsets:
            continue
        for facecolor in collection_any.get_facecolors():
            if all(abs(float(a) - b) < 1e-6 for a, b in zip(facecolor, gold)):
                return True
    return False


def _has_distinct_edge_colours(ax) -> bool:
    for collection in ax.collections:
        array = collection.get_array()
        if array is not None and len(array) >= 2:
            if len({float(v) for v in array}) == len(array):
                return True
        if hasattr(collection, "get_colors"):
            colours = [
                tuple(round(float(v), 6) for v in row)
                for row in collection.get_colors()
            ]
            if len(colours) >= 2 and len(set(colours)) == len(colours):
                return True
    return False


def test_plot_returns_figure_and_axis_with_source_and_sensors():
    plotter = _plotter_with_pipe_graph()

    fig, ax = plotter.plot(
        source="J1",
        sensors=["J2"],
        show_labels=False,
    )

    try:
        legend_labels = [text.get_text() for text in ax.get_legend().get_texts()]
        assert "Sensors" in legend_labels
        assert "Transient source" in legend_labels
        assert _has_gold_scatter_at(ax, (0, 0))
    finally:
        plt.close(fig)


def test_plot_saves_png_with_source(tmp_path):
    plotter = _plotter_with_pipe_graph()
    save_path = tmp_path / "network.png"

    fig, ax = plotter.plot(source="J1", save_path=save_path, show_labels=False)

    try:
        assert save_path.is_file()
        assert save_path.stat().st_size > 0
        assert fig.number in plt.get_fignums()
        assert _has_gold_scatter_at(ax, (0, 0))
    finally:
        plt.close(fig)


def test_plot_ignores_unknown_source():
    plotter = _plotter_with_pipe_graph()

    fig, ax = plotter.plot(source="missing", show_labels=False)

    try:
        legend = ax.get_legend()
        assert legend is not None
        legend_labels = [text.get_text() for text in legend.get_texts()]
        assert "Transient source" not in legend_labels
        assert "Junctions" in legend_labels
        assert not _has_gold_scatter_at(ax, (0, 0))
    finally:
        plt.close(fig)


def test_plot_colors_pipes_by_caller_supplied_edge_attribute(tmp_path):
    plotter = _plotter_with_pipe_graph()
    for (u, v), flow in zip(plotter.graph.edges(), (1.5, 3.0)):
        plotter.graph.edges[u, v]["flow"] = flow
    save_path = tmp_path / "flow.png"

    fig, ax = plotter.plot(
        pipe_color_property="flow",
        save_path=save_path,
        show_labels=False,
    )

    try:
        assert save_path.is_file()
        assert save_path.stat().st_size > 0
        assert fig.number in plt.get_fignums()
        assert _has_distinct_edge_colours(ax)
        assert len(fig.axes) > 1
        colourbar_tick_labels = {
            text.get_text()
            for colourbar_ax in fig.axes[1:]
            for text in colourbar_ax.get_yticklabels()
        }
        assert "1.5" in colourbar_tick_labels
        assert "3" in colourbar_tick_labels
    finally:
        plt.close(fig)
