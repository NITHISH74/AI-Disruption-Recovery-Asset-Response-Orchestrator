"""Post-approval agents. Only the store may commit operational changes."""
from collections import Counter
from datetime import datetime, timedelta, timezone
from .health_events import ALARMS
from .notifications import make_notifications
from .recovery import PlanConflict

# Estimated minimum inspection time and verification allowance, in minutes.
PROFILES = {
    'storm': ('Airfield operations', 'Weather closure reported. Verify runway condition and clearance.', 30, 15),
    'signal': ('Rail signalling', 'Signal outage reported. Request circuit inspection and clearance.', 60, 30),
    'engine': ('Fleet maintenance', 'Engine fault reported. Request inspection and return-to-service review.', 120, 45),
}


def triage(event, impact):
    if event['type']=='crew_noshow':
        return dict(team='Crew scheduling', diagnosis='Find qualified relief and verify duty coverage.',
                    requires_order=False)
    team, diagnosis, minimum, verification = PROFILES[event['type']]
    health=event.get('health')
    if health:
        diagnosis=ALARMS[health['alarm']][3]+'. '+diagnosis
    minutes = max(minimum, round(60*event['duration_h'])) + verification
    lower_urgency=event['type']=='storm' or (health and health['severity']=='warning')
    priority='Medium' if lower_urgency and impact.get('pax_count',0)<100 else 'High'
    return dict(team=team, diagnosis=diagnosis, requires_order=True,priority=priority,
                estimate_min=minutes, verification_min=verification, minimum_min=minimum)


def work_order(state):
    assessment=triage(state['event'],state['impact'])
    if not assessment['requires_order']:
        return None
    start=datetime.now(timezone.utc)
    end=start+timedelta(minutes=assessment['estimate_min'])
    return dict(id='WO-'+state['id'],incident_id=state['id'],asset=state['event']['asset_id'],
                diagnosis=assessment['diagnosis'],team=assessment['team'],priority=assessment['priority'],
                window_start=start.isoformat(),window_end=end.isoformat(),
                eta=f"{assessment['estimate_min']/60:g}h",status='Open')


class ExecutionAgent:
    def run(self, state, store):
        decision=state.get('decision') or {}
        if (decision.get('action')!='approve' or
                decision.get('plan_version')!=state.get('plan_version')):
            raise PlanConflict('Current approval required')
        option=next((o for o in state['options'] if o['option_id']==decision.get('option_id')),None)
        if not option or not option.get('approvable',True):
            raise PlanConflict('No eligible approved option')
        return option,store.execute_plan(state,option)


class NotificationAgent:
    def run(self,state,store):
        if state.get('status')!='executing':
            raise PlanConflict('Execution required before notification')
        current=store.vehicle_data() if store.name=='supabase' else store.network_data()[0]
        notes=make_notifications(state,state['affected_bookings'],state['original_vehicles'],
                                 current,state['executed'])
        for note in notes:
            note['plan_version']=state.get('plan_version',1)
        store.add_notifications(state['id'],notes)
        state['notifications']=store.get_notifications(state['id'])
        return Counter(n['language'] for n in notes)

    def rebook(self,state,store,request):
        # Identity and ownership are authenticated at the HTTP boundary.
        offered=any(n.get('passenger_id')==request.passenger_id
                    and n.get('booking_id')==request.booking_id
                    and request.vehicle_id in n.get('alternatives',[])
                    and n.get('plan_version',1)==state.get('plan_version',1)
                    for n in store.get_notifications(state['id']))
        if not offered:
            raise PlanConflict('Alternative unavailable for this booking')
        return store.rebook_real(state['id'],request.passenger_id,request.booking_id,request.vehicle_id)
