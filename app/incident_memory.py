"""Optional, bounded Graphify MCP bridge. No free text enters the planner."""
import asyncio
import hashlib
import json
import os
import re
from urllib.parse import urlsplit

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
        if not isinstance(result,dict) or result.get('error') or result.get('ok') is False:
            raise ValueError('Invalid response')
        return 'responded',result
    except Exception:
        return 'unavailable',{}


class MemoryAgent:
    def recall(self,store,event):
        if event not in EVENTS:
            raise ValueError('Unknown disruption')
        try:
            history=store.outcomes(event)
            local='available'
        except Exception:
            history=[]
            local='unavailable'
        status,data=call('recall',query='Syncria recovery '+event)
        # Only recognized outcome markers are exposed. External advice cannot
        # double-count local evidence or authorize execution.
        markers=set()
        facts=data.get('facts')
        if isinstance(facts,list):
            for fact in facts[:20]:
                if not isinstance(fact,dict):
                    continue
                text=fact.get('text') or fact.get('statement') or fact.get('fact')
                if isinstance(text,str):
                    match=re.fullmatch(r'Syncria recovery '+event+r' ([ABC]) (seated|shortfall) ([a-f0-9]{20})',text)
                    if match:
                        markers.add(match.groups())
        summary={code:{'samples':sum(c==code for c,_,_ in markers),
                       'seated':sum(c==code and outcome=='seated' for c,outcome,_ in markers)}
                 for code in 'ABC' if any(c==code for c,_,_ in markers)}
        return history,dict(local=local,samples=len(history),graphify=status,prior=summary)

    def remember(self,state):
        event=state['event']['type']
        code=state['decision']['option_id']
        if event not in EVENTS or code not in ('A','B','C'):
            return 'skipped'
        changes=state['executed']['changes']
        if not changes:
            return 'no_displacements'
        outcome='seated' if all(c.get('to_vehicle') for c in changes) else 'shortfall'
        key=hashlib.sha256(f"{state['id']}/{state['plan_version']}".encode()).hexdigest()[:20]
        status,_=call('remember',session_id='recovery-'+key,
                      text=f'Syncria recovery {event} {code} {outcome} {key}',tags=['syncria',event])
        return status
