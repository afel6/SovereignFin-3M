"""The PyTorch Geometric classes the graph model uses, imported without a deprecation notice.

torch_geometric calls torch.jit.script while it is imported, and torch answers with a
FutureWarning about that internal call. Nothing in this project can act on it, and it would add
two lines, the install path included, to the one line each command prints.
"""

import warnings

JIT_DEPRECATION = r"`torch\.jit\.script` is deprecated"

with warnings.catch_warnings():
    warnings.filterwarnings("ignore", message=JIT_DEPRECATION, category=FutureWarning)
    from torch_geometric.data import HeteroData
    from torch_geometric.nn import HeteroConv, SAGEConv

__all__ = ["HeteroConv", "HeteroData", "SAGEConv"]
