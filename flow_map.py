from collections import defaultdict
from graphlib import TopologicalSorter


def layout(nodes, edges):
    """Lay out a filtered synthetic DAG with a column per transfer depth."""
    parents = defaultdict(list)
    for edge in edges:
        parents[edge['dst']].append(edge['src'])
    depth = {}
    columns = defaultdict(list)
    for key in TopologicalSorter(dict(parents)).static_order():
        depth[key] = max((depth[p]+1 for p in parents[key]), default=0)
        columns[depth[key]].append(key)
    height = max(330,max(map(len,columns.values()))*168)
    positions = {}
    for level,keys in columns.items():
        def order(key):
            center = sum(positions[p][1] for p in parents[key])/max(1,len(parents[key]))
            return center, nodes[key]['kind'] not in ('Linked','Recipient')
        keys.sort(key=order)
        for i,key in enumerate(keys):
            positions[key] = (100+level*326, height/2+(i-(len(keys)-1)/2)*168)
    links = []
    for e in edges:
        x,y = positions[e['src']]
        u,v = positions[e['dst']]
        # Cubic paths leave and enter each oval horizontally.
        mid = (x+u)/2
        path = f'M{x+77},{y} C{mid},{y} {mid},{v} {u-83},{v}'
        links.append((e,path,mid,(y+v)/2))
    return 200+326*max(depth.values()), height, positions, links
