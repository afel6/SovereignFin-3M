"""Full-batch heterogeneous GraphSAGE for transaction anomaly scoring."""

import copy
from dataclasses import dataclass

import numpy as np
import torch
from torch import nn

from rdl_engine.graph import EDGE_TYPES, TXN
from rdl_engine.metrics import average_precision
from rdl_engine.pyg import HeteroConv, HeteroData, SAGEConv

NUM_CONV_LAYERS = 2


@dataclass(frozen=True)
class GnnConfig:
    hidden: int = 64
    epochs: int = 40
    lr: float = 0.01
    weight_decay: float = 1e-4
    dropout: float = 0.2
    eval_every: int = 10


class HeteroSage(nn.Module):
    def __init__(
        self,
        in_dims: dict[str, int],
        hidden: int,
        dropout: float,
        edge_types=EDGE_TYPES,
    ) -> None:
        super().__init__()
        self.inputs = nn.ModuleDict({k: nn.Linear(d, hidden) for k, d in in_dims.items()})
        self.convs = nn.ModuleList(
            HeteroConv(
                {et: SAGEConv((hidden, hidden), hidden) for et in edge_types},
                aggr="sum",
            )
            for _ in range(NUM_CONV_LAYERS)
        )
        self.dropout = nn.Dropout(dropout)
        self.head = nn.Linear(hidden, 1)

    def forward(self, x_dict, edge_index_dict) -> torch.Tensor:
        h = {k: self.inputs[k](x) for k, x in x_dict.items()}
        for i, conv in enumerate(self.convs):
            h = conv(h, edge_index_dict)
            if i < len(self.convs) - 1:
                h = {k: self.dropout(torch.relu(v)) for k, v in h.items()}
        return self.head(h[TXN]).squeeze(-1)


def _in_dims(graph: HeteroData) -> dict[str, int]:
    return {k: int(graph[k].x.shape[1]) for k in graph.node_types}


def predict_gnn(model: HeteroSage, graph: HeteroData) -> np.ndarray:
    model.eval()
    with torch.no_grad():
        logits = model(graph.x_dict, graph.edge_index_dict)
        return torch.sigmoid(logits).numpy().astype(np.float64)


def _val_ap(model, graph, pos, y) -> float:
    return average_precision(y, predict_gnn(model, graph)[pos])


def fit_gnn(
    train_graph: HeteroData,
    train_pos: np.ndarray,
    train_y: np.ndarray,
    val_graph: HeteroData,
    val_pos: np.ndarray,
    val_y: np.ndarray,
    config: GnnConfig,
    seed: int,
) -> HeteroSage:
    torch.manual_seed(seed)
    np.random.seed(seed)
    model = HeteroSage(
        _in_dims(train_graph),
        config.hidden,
        config.dropout,
        edge_types=tuple(train_graph.edge_types),
    )
    optimizer = torch.optim.Adam(model.parameters(), lr=config.lr, weight_decay=config.weight_decay)
    n_pos = int(np.count_nonzero(train_y))
    pos_weight = torch.tensor((len(train_y) - n_pos) / max(n_pos, 1), dtype=torch.float32)
    loss_fn = nn.BCEWithLogitsLoss(pos_weight=pos_weight)
    index = torch.from_numpy(np.asarray(train_pos, dtype=np.int64))
    target = torch.from_numpy(np.asarray(train_y, dtype=np.float32))
    best_ap, best_state = -1.0, copy.deepcopy(model.state_dict())
    for epoch in range(1, config.epochs + 1):
        model.train()
        optimizer.zero_grad(set_to_none=True)
        logits = model(train_graph.x_dict, train_graph.edge_index_dict)
        loss_fn(logits[index], target).backward()
        optimizer.step()
        if epoch % config.eval_every == 0 or epoch == config.epochs:
            ap = _val_ap(model, val_graph, val_pos, val_y)
            if ap > best_ap:
                best_ap, best_state = ap, copy.deepcopy(model.state_dict())
    model.load_state_dict(best_state)
    return model
