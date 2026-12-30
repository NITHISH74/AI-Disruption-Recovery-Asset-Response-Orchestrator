"""Optional, bounded Graphify MCP bridge. No free text enters the planner."""
import asyncio
import hashlib
import json
import os
import re
from urllib.parse import urlsplit

PREFIX='Syncria recovery '
EVENTS={'storm','engine','signal','crew_noshow'}


async def exchange(url, token, name, args):
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client
    import httpx
    async with asyncio.timeout(5):
        async with httpx.AsyncClient(headers={'Authorization':'Bearer '+token},timeout=4) as client:
            async with streamable_http_client(url,http_client=client) as (read,write,_):
                async with ClientSession(read,write) as session:
                    await session.initialize()
                    result=await session.call_tool(name,args)
                    if result.isError:
                        raise ValueError('Memory tool failed')
                    if result.structuredContent is not None:
                        return result.structuredContent
                    return json.loads(result.content[0].text)


def call(name, **args):
    url=os.getenv('GRAPHIFY_MCP_URL','')
    token=os.getenv('GRAPHIFY_MCP_TOKEN','')
    repo=os.getenv('GRAPHIFY_REPOSITORY','')
    if not (url and token and repo):
        return 'disabled',{}
    try:
        if urlsplit(url).scheme!='https':
            raise ValueError('HTTPS required')
        result=asyncio.run(exchange(url,token,name,dict(repository_id=repo,**args)))
        if not isinstance(result,dict) or result.get('error') or result.get('ok') is False or result.get('stored') is False:
            raise ValueError('Invalid response')
        return 'responded',result
    except Exception:
        return 'unavailable',{}


class MemoryAgent:
    def recall(self,store,event):
        if event not in EVENTS:
            raise ValueError('Unknown disruption')
        status,data=call('recall',query=PREFIX+event,include_turns=True)
        if status != 'responded':
            try:
                history=store.outcomes(event)
            except Exception:
                return [],dict(source='none',local='unavailable',samples=0,graphify=status,prior={})
            return history,dict(source='fallback',local='available',samples=len(history),graphify=status,prior={})
        # The graph is authoritative even when it has no matching outcomes.
        markers={}
        facts=[row for field in ('facts','turns') if isinstance(data.get(field),list) for row in data[field][:50]]
        for fact in facts[:100]:
            if not isinstance(fact,dict):
                continue
            text=fact.get('text') or fact.get('statement') or fact.get('fact') or fact.get('content')
            if isinstance(text,str):
                match=re.fullmatch(re.escape(PREFIX)+event+r' ([ABC]) (seated|shortfall|no-displacements) ([a-f0-9]{20})',text)
                if match:
                    code,outcome,key=match.groups()
                    outcome=(code,outcome)
                    markers[key]=outcome if key not in markers or markers[key]==outcome else None
        history=[dict(chosen_option=code,success=outcome!='shortfall')
                 for marker in markers.values() if marker is not None for code,outcome in (marker,)]
        summary={code:{'samples':sum(row['chosen_option']==code for row in history),
                       'seated':sum(row['chosen_option']==code and row['success'] for row in history)}
                 for code in 'ABC' if any(row['chosen_option']==code for row in history)}
        return history,dict(source='graphify',local='unused',samples=len(history),graphify=status,prior=summary)

    def remember(self,state):
        event=state['event']['type']
        code=state['decision']['option_id']
        if event not in EVENTS or code not in ('A','B','C'):
            return 'skipped'
        changes=state['executed']['changes']
        outcome=('seated' if all(c.get('to_vehicle') for c in changes) else 'shortfall') if changes else 'no-displacements'
        key=hashlib.sha256(f"{state['id']}/{state['plan_version']}".encode()).hexdigest()[:20]
        status,_=call('remember',session_id='recovery-'+key,
                      text=f'{PREFIX}{event} {code} {outcome} {key}',tags=['syncria',event])
        return status
