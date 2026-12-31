"""Deterministic LangGraph conductor with an explicit human interrupt."""
import os
from typing import TypedDict, Any
from langgraph.graph import StateGraph, START, END
from langgraph.types import interrupt
import sqlite3

class OpsState(TypedDict, total=False):
    incident_id: str
    id: str
    event: dict
    disruption: dict | None
    impact: dict | None
    options: list[dict]
    decision: dict | None
    executed: Any
    notifications: list[dict]
    work_order: dict | None
    agent_log: list[dict]
    logs: list[dict]
    status: str
    created_at: str
    work_orders: list[dict]
    affected_bookings: list[dict]
    original_vehicles: list[dict]
    reject_count: int
    plan_version: int
    previous_pax: int
    savings: dict
    triage: dict
    memory: dict
    notification_summary: dict
    agent_detector: dict
    agent_impact: dict
    agent_recommendation: dict
    restore: bool
    approval_deadline: str

def make_checkpointer():
    shared=os.getenv('DB_BACKEND','sqlite').lower()=='supabase'
    backend=os.getenv('CHECKPOINTER') or ('postgres' if shared else 'sqlite')
    if backend=='postgres':
        from langgraph.checkpoint.postgres import PostgresSaver
        from psycopg_pool import ConnectionPool

        def configure(connection):
            connection.execute('SET search_path TO syncria_checkpoints')

        pool = ConnectionPool(
            os.environ['DATABASE_URL'], min_size=0, max_size=4, timeout=15, open=True,
            kwargs={'autocommit': True, 'connect_timeout': 8,
                    'prepare_threshold': None, 'sslmode': 'require'},
            configure=configure, check=ConnectionPool.check_connection,
        )
        saver = PostgresSaver(pool)
        try:
            with pool.connection() as connection:
                connection.execute('CREATE SCHEMA IF NOT EXISTS syncria_checkpoints')
            saver.setup()
        except Exception:
            pool.close()
            raise
        return saver
    if shared or backend!='sqlite':
        raise RuntimeError('Use postgres for Supabase or sqlite for local checkpoints')
    from langgraph.checkpoint.sqlite import SqliteSaver
    from pathlib import Path
    path=os.getenv('SYNCRIA_DB',str(Path(__file__).resolve().parent.parent/'syncria.db'))
    return SqliteSaver(sqlite3.connect(path+'.checkpoints.db',check_same_thread=False))

def build_graph(detect, impact, plan, execute, notify):
    def detect_node(state):
        if not state.get('restore'): detect(state)
        return state
    def impact_node(state):
        if not state.get('restore'): impact(state)
        return state
    def plan_node(state):
        if not state.get('restore'): plan(state)
        state['restore']=False
        return state
    def approve_node(state):
        decision=interrupt({'options':state['options'],'incident_id':state['id']})
        state['decision']=decision
        return state
    def route(state): return 'execute' if state['decision']['action']=='approve' else 'plan'
    def execute_node(state): execute(state); return state
    def notify_node(state): notify(state); return state
    g=StateGraph(OpsState)
    for name,node in [('detect',detect_node),('impact',impact_node),('plan',plan_node),('approve',approve_node),('execute',execute_node),('notify',notify_node)]: g.add_node(name,node)
    g.add_edge(START,'detect');g.add_edge('detect','impact');g.add_edge('impact','plan');g.add_edge('plan','approve')
    g.add_conditional_edges('approve',route,{'execute':'execute','plan':'plan'})
    g.add_edge('execute','notify');g.add_edge('notify',END)
    return g.compile(checkpointer=make_checkpointer())
