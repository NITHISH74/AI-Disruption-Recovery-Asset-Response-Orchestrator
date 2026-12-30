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


def triage(event, impact, density=None):
    if event.get('service_status'):
        return dict(team='Service control', diagnosis='Verify feed status and coordinate traveler recovery.',
                    requires_order=False)
    if event['type']=='crew_noshow' and not event.get('physical_asset_id'):
        return dict(team='Crew scheduling', diagnosis='Find qualified relief and verify duty coverage.',
                    requires_order=False)
    if event['type']=='crew_noshow':
        team, diagnosis, minimum, verification = (
            'Maintenance and crew scheduling', 'Inspect reported physical asset and coordinate qualified relief.', 30, 15)
    else:
        team, diagnosis, minimum, verification = PROFILES[event['type']]
    if policy:=event.get('policy'):
        minimum,verification=policy['repair_window_minutes'],policy['clearance_minutes']
    health=event.get('health')
    if health:
        diagnosis=ALARMS[health['alarm']][3]+'. '+diagnosis
    if density and density.get('status')=='High':
        age=(datetime.now(timezone.utc)-datetime.fromisoformat(density['timestamp'])).total_seconds()
        if 0 <= age <= 300:
            verification+=15
            diagnosis+=' High crowd reading. Allow 15 additional minutes for clearance.'
    minutes = minimum+verification if event.get('policy') and event['type'] in ('engine','signal') else max(minimum, round(60*event['duration_h'])) + verification
    lower_urgency=event['type']=='storm' or (health and health['severity']=='warning')
    priority='Medium' if lower_urgency and impact.get('pax_count',0)<100 else 'High'
    return dict(team=team, diagnosis=diagnosis, requires_order=True,priority=priority,
                estimate_min=minutes, verification_min=verification, minimum_min=minimum)


def work_order(state):
    assessment=triage(state['event'],state['impact'],state.get('crowd_density'))
    if not assessment['requires_order']:
        return None
    start=datetime.now(timezone.utc)
    end=start+timedelta(minutes=assessment['estimate_min'])
    return dict(id='WO-'+state['id'],incident_id=state['id'],asset=state['event'].get('physical_asset_id') or state['event']['asset_id'],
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
        from .integrations import ticket, ensure_current
        ensure_current(store,state)
        from .operator_rules import load_policy
        if state['event'].get('policy')!=load_policy():
            raise PlanConflict('Operator rules changed. Fresh review required.')
        return option,ticket(store,state,option,lambda:store.execute_plan(state,option))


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
        from .integrations import ticket
        option=dict(groups=[dict(booking_ids=[request.booking_id],vehicle_id=request.vehicle_id)])
        return ticket(store,state,option,lambda:store.rebook_real(
            state['id'],request.passenger_id,request.booking_id,request.vehicle_id),exchange=request)
