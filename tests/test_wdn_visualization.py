"""Tests for EPANET network visualization."""

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import networkx as nx  # noqa: E402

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
    finally:
        plt.close(fig)


def test_plot_saves_png_with_source(tmp_path):
    plotter = _plotter_with_pipe_graph()
    save_path = tmp_path / "network.png"

    fig, _ = plotter.plot(source="J1", save_path=save_path, show_labels=False)

    assert save_path.is_file()
    assert save_path.stat().st_size > 0
    plt.close(fig)


def test_plot_ignores_unknown_source():
    plotter = _plotter_with_pipe_graph()

    fig, ax = plotter.plot(source="missing", show_labels=False)

    try:
        assert fig is not None
        assert ax is not None
    finally:
        plt.close(fig)


def test_plot_colors_pipes_by_caller_supplied_edge_attribute(tmp_path):
    plotter = _plotter_with_pipe_graph()
    for (u, v), flow in zip(plotter.graph.edges(), (1.5, 3.0)):
        plotter.graph.edges[u, v]["flow"] = flow
    save_path = tmp_path / "flow.png"

    fig, _ = plotter.plot(
        pipe_color_property="flow",
        save_path=save_path,
        show_labels=False,
    )

    assert save_path.is_file()
    assert save_path.stat().st_size > 0
    plt.close(fig)
