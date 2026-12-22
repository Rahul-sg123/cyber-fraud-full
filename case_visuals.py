"""Read-only visual answers from the active case's authorized records."""
import re
from collections import Counter
from visual_filters import select_records

from webmind.core.types import TableResult
from webmind.intelligence.analytics import chart_from_aggregate, histogram


def visual_answer(question, case, nodes, edges, logs):
    words = set(re.findall(r'[a-z]+', question.lower()))
    table = bool(words & {'table','tables','tabular','tabulate','spreadsheet'})
    style = next((s for s in ('histogram','scatter','area','pie','line','bar') if s in words), None)
    if words & {'donut','doughnut'}:
        style = 'pie'
    graph = bool(words & {'graph','graphs','network','diagram','flowchart','map'})
    chart = bool(style or words & {'chart','charts','plot','visualize','visualise','visualization','visualisation'})
    if not (graph or chart or table):
        return None
    risk = bool(words & {'risk','scores','score','risks'})
    audit = bool(words & {'log','logs','audit','activity','history'} and not words & {'transaction','transactions','transfer','transfers'})
    if words & {'accounts','banks'} and not words & {'flow','transactions','transfers','money','network','graph','map'}:
        risk = True
    result = {'question':question}
    if case['verified'] and not audit:
        nodes,edges,labels=select_records(question,nodes,edges,risk)
        result['filter_labels']=labels
        if not (nodes if risk else edges):
            return dict(result,visual_note='No matching records in this case. Try a wider range.')
    if audit:
        if table:
            result['audit_rows'] = logs
        counts = Counter(entry['action'] for entry in logs)
        rows = [{'Action':key,'Entries':n} for key,n in counts.items()]
        title, dim, metric = 'Case activity by action','Action','Entries'
    elif table and words & {'victim','complaint','contact'} and not risk and not words & {'transfer','transactions','transaction','transfers'}:
        rows = [{'Victim':case['name'],'Email':case['owner'],'Phone':case['phone'],
                 'Account':case['src'],'Status':case['status'],'Reported INR':case['amount']/100}]
        title, dim, metric = 'Complaint details','Account','Reported INR'
    elif not case['verified']:
        result['visual_note'] = 'Only the reported transfer is available. Verify the transaction to unlock the account graph, risk scores and onward transfers.'
        rows = [{'From':case['src'],'To':case['dst'],'Date and time (IST)':case['stamp'].replace('T',' '),
                 'Reported INR':case['amount']/100}]
        title, dim, metric = 'Reported transfer · unverified','To','Reported INR'
        table = True
        chart = graph = False
    elif risk:
        rows = [{'Account':key,'Role':a['kind'],'Bank':a['bank'],'Risk':a['risk']} for key,a in nodes.items()]
        title, dim, metric = 'Account risk · out of 100','Account','Risk'
    else:
        if graph and (not style or 'network' in words or 'map' in words):
            result.update(show_flow=True,nodes=nodes,edges=edges)
        rows = [{'Reference':t['id'],'Time (IST)':t['stamp'].replace('T',' '),'From':t['src'],
                 'To':t['dst'],'Type':t['category'],'Amount INR':t['amount']/100} for t in edges]
        title, dim, metric = 'Transfers in time order','Reference','Amount INR'
        if chart or style:
            result['visual_note'] = 'Each transfer is shown separately. Onward transfers can move the same funds again.'
    data = TableResult(columns=list(rows[0]),rows=rows,total_rows=len(rows),dataset=case['id'])
    if table and not audit:
        result.update(data_table=data,table_title=title)
    if chart or (graph and not result.get('show_flow')):
        style = style or 'bar'
        if style=='histogram':
            spec = histogram([r[metric] for r in rows],metric,metric+' distribution')
        else:
            if style=='pie' and metric=='Amount INR' and not result.get('filter_labels'):
                # Only direct outflows share a meaningful denominator.
                outgoing = [r for r in rows if r['From']==case['dst']]
                data = TableResult(columns=data.columns, rows=outgoing, total_rows=len(outgoing), dataset=case['id'])
                title = 'Recipient outflows by destination'
                dim = 'To'
                result['visual_note'] = 'Shares cover only outgoing transfers from the direct recipient.'
            if style=='pie' and metric=='Risk':
                style = 'bar'
                result['visual_note'] = 'Risk scores are independent ratings. Bars compare them on the same 0–100 scale.'
            spec = chart_from_aggregate(data,[dim],[metric],style,title)
        y = spec.series[0].key
        values = [r[y] for r in spec.data]
        top = 100 if y=='Risk' else max(values) or 1
        total = sum(values) or 1
        points = []
        offset = 0
        for i,row in enumerate(spec.data):
            v = row[y]
            share = 100*v/total
            points.append(dict(label=row[spec.x_key],value=f'₹{v:,.2f}' if 'INR' in y else str(v),
                               x=60+(i+.5)*740/len(values),y=240-185*v/top,share=share,offset=offset))
            offset += share
        result.update(chart=spec,points=points,plot_width=max(850,150*len(points)))
        for i,point in enumerate(points):
            point['x']=60+(i+.5)*(result['plot_width']-110)/len(points)
    return result

