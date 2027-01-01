"""Graph algorithms the linter relies on (graph-format §0.3), over plain adjacency maps."""

from collections import deque
from collections.abc import Iterable, Mapping

type Adjacency = Mapping[str, Iterable[str]]


def reachable(adjacency: Adjacency, starts: Iterable[str]) -> set[str]:
    """Breadth-first search: every node reachable from `starts` (including them)."""
    seen: set[str] = set()
    queue = deque(s for s in starts if s in adjacency)
    seen.update(queue)
    while queue:
        node = queue.popleft()
        for successor in adjacency.get(node, ()):
            if successor in adjacency and successor not in seen:
                seen.add(successor)
                queue.append(successor)
    return seen


def reverse(adjacency: Adjacency) -> dict[str, set[str]]:
    reversed_: dict[str, set[str]] = {node: set() for node in adjacency}
    for node, successors in adjacency.items():
        for successor in successors:
            if successor in reversed_:
                reversed_[successor].add(node)
    return reversed_


def strongly_connected_components(adjacency: Adjacency) -> list[list[str]]:
    """Tarjan's algorithm (iterative); components in reverse topological order."""
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    on_stack: set[str] = set()
    stack: list[str] = []
    components: list[list[str]] = []
    counter = 0
    for root in adjacency:
        if root in index:
            continue
        work: list[tuple[str, Iterable[str]]] = [(root, iter(_succ(adjacency, root)))]
        index[root] = low[root] = counter
        counter += 1
        stack.append(root)
        on_stack.add(root)
        while work:
            node, successors = work[-1]
            advanced = False
            for successor in successors:
                if successor not in index:
                    index[successor] = low[successor] = counter
                    counter += 1
                    stack.append(successor)
                    on_stack.add(successor)
                    work.append((successor, iter(_succ(adjacency, successor))))
                    advanced = True
                    break
                if successor in on_stack:
                    low[node] = min(low[node], index[successor])
            if advanced:
                continue
            work.pop()
            if work:
                parent = work[-1][0]
                low[parent] = min(low[parent], low[node])
            if low[node] == index[node]:
                component: list[str] = []
                while True:
                    member = stack.pop()
                    on_stack.discard(member)
                    component.append(member)
                    if member == node:
                        break
                components.append(component)
    return components


def cyclic_components(adjacency: Adjacency) -> list[list[str]]:
    """Components that contain a cycle (more than one node, or a self-loop)."""
    return [
        component
        for component in strongly_connected_components(adjacency)
        if len(component) > 1 or component[0] in set(adjacency.get(component[0], ()))
    ]


def induced(adjacency: Adjacency, nodes: Iterable[str]) -> dict[str, list[str]]:
    keep = set(nodes)
    return {n: [s for s in adjacency.get(n, ()) if s in keep] for n in keep}


def _succ(adjacency: Adjacency, node: str) -> list[str]:
    return [s for s in adjacency.get(node, ()) if s in adjacency]
