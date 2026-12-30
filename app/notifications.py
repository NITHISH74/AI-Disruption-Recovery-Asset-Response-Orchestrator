"""Deterministic multilingual messages. One notification per affected passenger."""
from collections import Counter
from .intelligence import priority_ranks
from .recovery import Rules, instant

CAUSES = {
 'en': {'storm':'a storm','signal':'a signal failure','engine':'an engine fault','crew_noshow':'a crew absence'},
 'hi': {'storm':'तूफ़ान','signal':'सिग्नल खराबी','engine':'इंजन खराबी','crew_noshow':'कर्मीदल की अनुपस्थिति'},
 'ta': {'storm':'புயல்','signal':'சிக்னல் கோளாறு','engine':'இயந்திரக் கோளாறு','crew_noshow':'பணியாளர் வராதது'},
 'es': {'storm':'una tormenta','signal':'una avería de señal','engine':'una avería del motor','crew_noshow':'una ausencia de tripulación'} }

def confirmation(language,vehicle,departure):
    template={
        'hi':'आपकी सेवा {vehicle} पर पुनः बुकिंग की पुष्टि हुई। प्रस्थान {departure}।',
        'ta':'{vehicle} சேவையில் மறுபதிவு உறுதி செய்யப்பட்டது. புறப்பாடு {departure}.',
        'es':'Cambio confirmado al servicio {vehicle}. Salida {departure}.',
    }.get(language,'Rebooking confirmed on {vehicle} at {departure}.')
    return template.format(vehicle=vehicle,departure=departure)


def make_notifications(state, original_bookings, original_vehicles, current_vehicles, result):
    originals={v['id']:v for v in original_vehicles}; current={v['id']:v for v in current_vehicles}
    changes={c['booking_id']:c for c in result['changes']}; seen=set(); notes=[]
    from bisect import bisect_right
    from collections import defaultdict
    affected=set(state['impact']['affected_vehicles'])
    routes=defaultdict(list)
    rail_routes=defaultdict(list)
    for v in current_vehicles:
        if v['id'] in affected or v['status']!='scheduled' or v['available_seats']<=0: continue
        route=(v['origin'],v['destination'])
        routes[route].append(v)
        if v['mode']=='train': rail_routes[route].append(v)
    for services in (*routes.values(),*rail_routes.values()):
        services.sort(key=lambda v:(instant(v['departure']),v['id']))
    rules=Rules.model_validate(state['event'].get('constraints',{}))
    margins=state['impact'].get('duty_margin_seconds',{})
    def later(services,departure,count,source,connection):
        start=bisect_right(services,instant(departure),key=lambda v:instant(v['departure']))
        valid=[]
        for index in range(start,len(services)):
            v=services[index]
            wait=instant(v['departure'])-instant(departure)
            if wait<=0 or wait>rules.max_wait_hours*3600:
                continue
            if v['mode']!=source['mode'] and (not rules.allow_cross_mode or wait<rules.mode_change_min*60):
                continue
            if margins.get(v['id'],0)<0 or (rules.strict_crew and v['id'] not in margins):
                continue
            if rules.protect_connections and connection:
                onward=current.get(connection)
                if not onward or onward['status']=='canceled' or onward['origin']!=v['destination'] or not v.get('arrival'):
                    continue
                buffer=max(rules.min_connection_min,rules.mode_change_min if v['mode']!=onward['mode'] else 0)
                if instant(v['arrival'])+buffer*60>instant(onward['departure']):
                    continue
            valid.append(v)
            if len(valid)==count: break
        return valid
    ranks=priority_ranks(original_bookings,original_vehicles)
    # Prioritize canceled/unassigned journeys if a traveler has multiple bookings.
    ordered=sorted(original_bookings,key=lambda b:(b['booking_id'] not in changes, bool(changes.get(b['booking_id'],{}).get('to_vehicle')), b['booking_id']))
    for b in ordered:
        if b['vehicle_id'] not in affected or b['id'] in seen: continue
        seen.add(b['id']); old=originals[b['vehicle_id']]; change=changes.get(b['booking_id']); target=current.get(change.get('to_vehicle')) if change else None
        route=(old['origin'],old['destination'])
        source=target or current.get(old['id'],old)
        departure=source['departure']
        legs=change.get('leg_ids',[]) if change else b.get('leg_ids',[])
        if legs:
            source=current[legs[0]]
            departure=source['departure']
            route=(source['origin'],source['destination'])
        chosen=later(routes[route],departure,3,source,b.get('connecting_vehicle_id'))
        rail=later(rail_routes[route],departure,1,source,b.get('connecting_vehicle_id'))
        if rail and rail[0] not in chosen: chosen=chosen[:2]+rail
        if legs:
            onward=current[legs[1]]
            chosen=[v for v in later(routes[route],departure,20,source,legs[1])
                    if v.get('arrival') and instant(v['arrival'])+60*max(rules.min_connection_min,
                        rules.mode_change_min if v['mode']!=onward['mode'] else 0)<=instant(onward['departure'])][:3]
        alternatives=[v['id'] for v in chosen]; alt=', '.join(f"{v['id']} ({v['mode']}, {v['departure']})" for v in chosen) or '—'
        lang=b.get('language','en'); lang=lang if lang in CAUSES else 'en'; cause=CAUSES[lang][state['event']['type']]; eta=state['event']['expected_end']
        if state['event'].get('service_status'):
            cause={'en':'a service status update','hi':'सेवा स्थिति अपडेट','ta':'சேவை நிலை மாற்றம்','es':'una actualización del servicio'}[lang]
        if lang=='hi':
            outcome=(f"आपको {target['id']} पर {target['departure']} के लिए पुनः बुक किया गया है।" if target else ('अभी कोई सीट आवंटित नहीं हुई है।' if change else 'आपकी सेवा के लिए देरी की योजना स्वीकृत है।'))
            parts=[f"नमस्ते {b['name']}, आपकी सेवा {old['id']} {'रद्द है' if change else 'विलंबित है'}।",f"कारण: {cause}।",outcome,f"आप स्वयं विकल्प चुन सकते हैं (रेल सहित यदि उपलब्ध): {alt}।",f"अनुमानित सुधार: {eta}।"]
        elif lang=='ta':
            outcome=(f"உங்களுக்கு {target['id']} {target['departure']} சேவையில் மாற்றுப் பதிவு செய்யப்பட்டது." if target else ('இதுவரை இருக்கை ஒதுக்கப்படவில்லை.' if change else 'தாமதத் திட்டம் அங்கீகரிக்கப்பட்டுள்ளது.'))
            parts=[f"வணக்கம் {b['name']}, உங்கள் சேவை {old['id']} {'ரத்து செய்யப்பட்டது' if change else 'தாமதமானது'}.",f"காரணம்: {cause}.",outcome,f"நீங்கள் மாற்றைத் தேர்வு செய்யலாம் (ரயில் இருந்தால் உட்பட): {alt}.",f"மீட்பு மதிப்பீடு: {eta}."]
        elif lang=='es':
            outcome=(f"Le hemos reubicado en {target['id']} a las {target['departure']}." if target else ('Todavía no tiene un asiento asignado.' if change else 'Se aprobó un plan de demora para su servicio.'))
            parts=[f"Hola {b['name']}, su servicio {old['id']} está {'cancelado' if change else 'retrasado'}.",f"La causa es {cause}.",outcome,f"Puede elegir otra opción, incluido tren si está disponible: {alt}.",f"Recuperación estimada: {eta}."]
        else:
            outcome=(f"We rebooked you on {target['id']} at {target['departure']}." if target else ('No replacement seat has been assigned yet.' if change else 'A delay plan was approved for your service.'))
            parts=[f"Hi {b['name']}, your service {old['id']} is {'canceled' if change else 'delayed'}.",f"The cause is {cause}.",outcome,f"You can choose another option, including rail when available: {alt}.",f"Estimated recovery: {eta}."]
        if legs:
            label={'en':'Itinerary','es':'Itinerario','hi':'यात्रा मार्ग','ta':'பயண வழி'}[lang]
            parts.append(label+' · '+' → '.join(f"{key} ({current[key]['departure']})" for key in legs))
        notes.append({'leg_ids':legs,'kind':'initial','priority':ranks[b['booking_id']],'passenger_id':b['id'],'booking_id':b['booking_id'],'name':b['name'],'pnr':b['pnr'],'language':lang,'vehicle_id':old['id'],'rebooked_to':target['id'] if target else None,'body':' '.join(parts),'elements':{'what':parts[0],'why':parts[1],'done':parts[2],'choice':parts[3],'when':parts[4]},'alternatives':alternatives})
    return notes

GREETINGS={'en':'Hello {name}.','hi':'नमस्ते {name}।','ta':'வணக்கம் {name}.','es':'Hola {name}.'}

def greeting_templates(languages, incident_id=None, priority_languages=()):
    """One text-only model call per language, no traveler data or operational facts."""
    from concurrent.futures import ThreadPoolExecutor
    from .llm import get_llm
    def generate(lang):
        fallback=GREETINGS[lang]
        args=('You write short greetings for a transport notification. Return only a greeting, in the requested language, using the literal placeholder {name}; no other placeholders or facts.', f'Language: {lang}. Maximum 12 words.',fallback)
        if incident_id is None: result=get_llm(*args).strip()
        else: result=get_llm(*args,incident_id=incident_id,agent='communicator',priority=lang in priority_languages).strip()
        if result.count('{name}')!=1 or '{' in result.replace('{name}','') or '}' in result.replace('{name}','') or '<' in result or '>' in result or len(result.split())>12 or '\n' in result: return lang,fallback
        return lang,result
    with ThreadPoolExecutor(max_workers=4) as pool:
        return dict(pool.map(generate,sorted(set(languages) & set(GREETINGS))))
