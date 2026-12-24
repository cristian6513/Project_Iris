"""Chat uses Iris' Google owner and the Nous account's links; no accounts, network or provider tokens in tests."""
import asyncio
import json

import pytest
from core.app_actions import AppActionBridge, AppActionRegistry, OperationRejected
from core.google_actions import register_google_actions
from core.surface_registry import SurfaceRegistry
from core.capability_permissions import CapabilityPermissionStore

class Google:
    def __init__(self):
        self.calls=[]
        self.account={"id":"test-account","email":"ana@example.com","auth_state":"connected",
            "services":{k:{"granted":True,"enabled":True} for k in ("gmail.read","calendar.read")},"sync":{}}
    async def snapshot(self):
        self.calls.append("status")
        return {"available":True,"accounts":[self.account],"session":{"authorization_url":"secret"},"client":{"secret":"hidden"}}
    async def mail_cache(self):
        self.calls.append("mail_cache")
        return {"available":True,"accounts":[self.account],"messages":[{"account_id":"test-account","message":{
            "id":"remote-id","labelIds":["INBOX"],"internalDate":"12345","snippet":"texto ficticio",
            "payload":{"headers":[{"name":"Subject","value":"Prueba"},{"name":"From","value":"Ana"}]}}}],"warnings":[]}
    async def mail_body(self, account, message):
        self.calls.append(("body",account,message))
        return {"text":"cuerpo "*3000,"truncated":False,"html":"do not export","attachment":"hidden"}
    async def calendar_cache(self):
        self.calls.append("calendar_cache")
        return {"available":True,"accounts":[self.account],"calendars":[{"account_id":"test-account",
            "calendar":{"id":"primary","summary":"Personal","timeZone":"UTC"},
            "events":[{"id":"evt","summary":"Reunión","description":"private extra",
                "start":{"dateTime":"2026-10-23T10:00:00Z"},"end":{"dateTime":"2026-10-23T11:00:00Z"}}]}],"warnings":[]}

def registry(google, nous=None):
    r=AppActionRegistry()
    register_google_actions(r,lambda:google,lambda:nous)
    return r

def bridge(tmp_path,google,mode,nous=None):
    # Keep Hermes CLI discovery out of these isolated action tests. The real
    # policy evaluator reads this snapshot and still governs the bridge.
    store=CapabilityPermissionStore(tmp_path/'permissions.json')
    store.snapshot=lambda: {'capabilities':[{'id':'google.read','mode':mode}]}
    store.set_mode('google.read',mode)
    b=AppActionBridge(registry(google,nous),surfaces=SurfaceRegistry,capabilities=lambda:store)
    return b

def test_catalog_is_data_free_and_has_no_google_writes():
    g=Google(); r=registry(g)
    assert {(v['app'],v['action']) for v in r.catalog()} == {('conexiones','status'),('mail','list_messages'),('mail','read_message'),('calendar','list_events')}
    assert all(v['capability']=='google.read' and v['effect']=='read' for v in r.catalog())
    assert g.calls==[] and 'ana@' not in json.dumps(r.catalog())

@pytest.mark.parametrize('mode',['deny','ask'])
def test_no_read_before_permission(tmp_path,mode):
    g=Google(); b=bridge(tmp_path,g,mode)
    answer=asyncio.run(b.execute({'app':'conexiones','action':'status'}))
    assert answer['status'] in ('denied','unavailable')
    assert g.calls==[]

def test_status_does_not_export_session_or_client(tmp_path):
    g=Google(); b=bridge(tmp_path,g,'allow')
    answer=asyncio.run(b.execute({'app':'conexiones','action':'status'}))
    assert answer['status']=='ok' and answer['data']['accounts'][0]['email']=='ana@example.com'
    assert 'secret' not in json.dumps(answer) and 'client' not in answer['data'] and 'session' not in answer['data']


def test_periodic_sync_is_named_separately_from_chat_read_permission(tmp_path):
    async def run():
        g = Google()
        g.account['services']['gmail.read']['enabled'] = False
        b = bridge(tmp_path, g, 'allow')
        status = await b.execute({'app': 'conexiones', 'action': 'status'})
        service = status['data']['accounts'][0]['services']['gmail.read']
        assert service == {'granted': True, 'sync_enabled': False}
        assert 'permiso del chat' in status['data']['sync_note']
        listing = await b.execute({'app': 'mail', 'action': 'list_messages'})
        assert listing['status'] == 'ok' and listing['data']['messages']
    asyncio.run(run())

def test_mail_uses_same_owner_and_rechecks_disconnect(tmp_path):
    async def scenario():
        g=Google(); b=bridge(tmp_path,g,'allow')
        listing=await b.execute({'app':'mail','action':'list_messages'})
        assert listing['status']=='ok' and len(listing['data']['messages'])==1
        key=listing['data']['messages'][0]['id']
        detail=await b.execute({'app':'mail','action':'read_message','args':{'message_id':key}})
        assert detail['status']=='ok' and len(detail['data']['text'])==12000 and detail['data']['truncated']
        assert 'html' not in detail['data'] and 'attachment' not in detail['data']
        g.account['auth_state']='disconnected'
        assert not (await b.execute({'app':'mail','action':'list_messages'}))['data']['messages']
        g.calls.clear()
        assert (await b.execute({'app':'mail','action':'read_message','args':{'message_id':key}}))['status']=='unavailable'
        assert not any(isinstance(c,tuple) for c in g.calls)
    asyncio.run(scenario())

def test_calendar_is_bounded_and_uses_the_owner_cache(tmp_path):
    g=Google(); b=bridge(tmp_path,g,'allow')
    answer=asyncio.run(b.execute({'app':'calendar','action':'list_events','args':{'start':'2026-10-23','end':'2026-10-24'}}))
    assert answer['status']=='ok' and answer['data']['events'][0]['title']=='Reunión'
    assert g.calls==['calendar_cache'] and 'description' not in answer['data']['events'][0]

@pytest.mark.parametrize('app,action,args',[
    ('conexiones','status',{'token':'x'}),('mail','list_messages',{'limit':True}),
    ('mail','list_messages',{'limit':51}),('mail','list_messages',{'query':'x'*201}),
    ('mail','read_message',{'message_id':'../../private'}),
    ('calendar','list_events',{'start':'2026-01-01','end':'2026-03-01'}),
    ('calendar','list_events',{'start':'2026-10-23','end':'2026-10-24','time_zone':'../private'}),
])
def test_invalid_args_never_read(tmp_path,app,action,args):
    g=Google(); b=bridge(tmp_path,g,'allow')
    with pytest.raises(OperationRejected): asyncio.run(b.execute({'app':app,'action':action,'args':args}))
    assert not g.calls

def test_unavailable_owner_is_explicit(tmp_path):
    assert asyncio.run(bridge(tmp_path,None,'allow').execute({'app':'conexiones','action':'status'}))['status']=='unavailable'


@pytest.mark.parametrize('choice', ['allow', 'cancel', 'policy_changed'])
def test_google_data_is_read_only_after_local_confirmation(tmp_path, choice):
    from tests.test_app_actions import _Surface, _registry_with_surface, _ok
    g = Google()
    b = bridge(tmp_path, g, 'ask')
    def reply(intent):
        assert not g.calls
        assert intent['confirm_only'] is True
        assert intent['permission']['capability'] == 'google.read'
        assert 'proveedor de IA' in intent['operation']['summary']
        if choice == 'policy_changed':
            b._capabilities().snapshot = lambda: {'capabilities': [{'id': 'google.read', 'mode': 'deny'}]}
        return _ok(intent, permission_confirmed=choice != 'cancel')
    surface = _Surface(reply)
    surface.bridge = b
    surfaces = _registry_with_surface('hosts_iris_apps', surface)
    b._surfaces = lambda: surfaces
    answer = asyncio.run(b.execute({'app': 'conexiones', 'action': 'status'}))
    assert answer['status'] == ('ok' if choice == 'allow' else 'denied')
    assert g.calls == (['status'] if choice == 'allow' else [])


# ── Accounts linked in the Nous account (core/nous_connectors.py) ─────────────────────────────────
# The chat reads what Correo and Calendario show (QA34, 2026-12-16: Gmail linked only through Nous
# listed 100 mails in Correo while the chat said no account was connected). No network: the Nous
# service is the real one with a scripted worker, this test's folder as its profile and its own
# engine folder. Every address is synthetic.

from core.mail_service import WARNINGS as MAIL_WARNINGS
from core.nous_connectors import is_nous_account
from test_app_actions import _Surface, _registry_with_surface, _ok
from test_nous_connectors import Runner, calendar_read, mail_read, service as nous_service

NOUS_BODY = {"schema": "iris.mail-body/v1", "text": "Hola desde la nube", "source_format": "plain", "lossy": False,
             "attachments_omitted": False}
DAY = {'start': '2026-10-16', 'end': '2026-10-17', 'time_zone': 'America/Bogota'}


def nous_with_data(tmp_path, *, mail_email='nube@example.com', calendar_email='nube@example.com', allowed=True):
    """A Nous service that read Gmail and Google Calendar once, then Permisos set to ``allowed``."""
    def read(request):
        answer = {"ok": True, "services": {}}
        if "calendar.read" in request["services"]:
            answer["services"].update(calendar_read(email=calendar_email)["services"])
        if "gmail.read" in request["services"]:
            answer["services"].update(mail_read(email=mail_email)["services"])
        return answer
    runner = Runner(read=read, body={"ok": True, "body": NOUS_BODY})
    nous, flag = nous_service(tmp_path, runner)
    asyncio.run(nous.sync_now())
    flag["allowed"] = allowed
    runner.requests.clear()
    return nous, flag, runner


def test_status_lists_the_nous_accounts_without_google_on_this_pc(tmp_path):
    nous, _, runner = nous_with_data(tmp_path)
    answer = asyncio.run(bridge(tmp_path, None, 'allow', nous=nous).execute({'app': 'conexiones', 'action': 'status'}))
    assert answer['status'] == 'ok'
    data = answer['data']
    assert data['available'] is True and data['cloud_connectors']['allowed'] is True and data['notes'] == []
    rows = data['accounts']
    assert {row['source'] for row in rows} == {'nous'} and all(is_nous_account(row['id']) for row in rows)
    assert sorted(service for row in rows for service in row['services']) == ['calendar.read', 'gmail.read']
    assert all(row['email'] == 'nube@example.com' and row['auth_state'] == 'connected' for row in rows)
    gmail = data['cloud_connectors']['services']['gmail.read']
    assert gmail['in_use'] is True and gmail['accounts_read'] == 1 and gmail['unread'] is False
    assert 'nacc_' in data['source_note']
    assert runner.requests == []  # status never starts the engine or reaches Nous


def test_status_shows_both_sources_and_an_address_on_both_once(tmp_path):
    # This PC has ana@ (Gmail and Calendar). Nous has nube@ for Gmail and ana@ for Calendar.
    nous, _, _ = nous_with_data(tmp_path, calendar_email='ana@example.com')
    g = Google()
    data = asyncio.run(bridge(tmp_path, g, 'allow', nous=nous).execute({'app': 'conexiones', 'action': 'status'}))['data']
    rows = [(row['source'], row['email'], tuple(row['services'])) for row in data['accounts']]
    assert rows[0] == ('google', 'ana@example.com', ('gmail.read', 'calendar.read'))
    assert ('nous', 'nube@example.com', ('gmail.read',)) in rows
    assert not [row for row in rows if row[0] == 'nous' and row[1] == 'ana@example.com']  # read from this PC
    assert g.calls == ['status']  # no Google cache read for status


def test_blocked_cloud_connectors_are_named_and_nothing_reaches_nous(tmp_path):
    nous, _, runner = nous_with_data(tmp_path, allowed=False)
    g = Google()
    b = bridge(tmp_path, g, 'allow', nous=nous)
    status = asyncio.run(b.execute({'app': 'conexiones', 'action': 'status'}))['data']
    assert status['cloud_connectors'] == {'allowed': False}
    assert [row['source'] for row in status['accounts']] == ['google']
    assert any('«Conectores en la nube»' in note and 'Permisos' in note for note in status['notes'])
    listing = asyncio.run(b.execute({'app': 'mail', 'action': 'list_messages'}))['data']
    assert [row['account_id'] for row in listing['messages']] == ['test-account']
    assert listing['notes'] == []  # Google on this PC answers: no word about the cloud
    alone = bridge(tmp_path, None, 'allow', nous=nous)
    empty = asyncio.run(alone.execute({'app': 'mail', 'action': 'list_messages'}))
    assert empty['status'] == 'ok' and empty['data']['messages'] == [] and empty['data']['accounts'] == []
    assert any('«Conectores en la nube»' in note for note in empty['data']['notes'])
    events = asyncio.run(alone.execute({'app': 'calendar', 'action': 'list_events', 'args': DAY}))['data']
    assert events['events'] == [] and any('«Conectores en la nube»' in note for note in events['notes'])
    kept = asyncio.run(b.execute({'app': 'mail', 'action': 'list_messages', 'args': {'account_id': 'nacc_' + 'b' * 32}}))
    assert kept['status'] == 'unavailable' and any('«Conectores en la nube»' in note for note in kept['data']['notes'])
    assert runner.requests == []


def test_mail_lists_and_reads_a_message_of_the_nous_account(tmp_path):
    nous, _, runner = nous_with_data(tmp_path)
    g = Google()
    b = bridge(tmp_path, g, 'allow', nous=nous)
    listing = asyncio.run(b.execute({'app': 'mail', 'action': 'list_messages'}))['data']
    assert {row['source'] for row in listing['accounts']} == {'google', 'nous'} and listing['nous_pending'] is False
    messages = {row['account_id']: row for row in listing['messages']}
    nacc = next(key for key in messages if is_nous_account(key))
    assert 'test-account' in messages and messages[nacc]['subject'] == 'Asunto' and messages[nacc]['unread'] is True
    only = asyncio.run(b.execute({'app': 'mail', 'action': 'list_messages', 'args': {'account_id': nacc}}))['data']
    assert [row['account_id'] for row in only['messages']] == [nacc]
    detail = asyncio.run(b.execute({'app': 'mail', 'action': 'read_message', 'args': {'message_id': messages[nacc]['id']}}))
    assert detail['status'] == 'ok' and detail['data']['text'] == 'Hola desde la nube' and detail['data']['truncated'] is False
    assert runner.requests == [{'command': 'body', 'message_id': 'm1', 'alias': None}]
    assert not [call for call in g.calls if isinstance(call, tuple)]  # Google was not asked for that body


def test_calendar_events_include_the_nous_account(tmp_path):
    nous, _, _ = nous_with_data(tmp_path)
    answer = asyncio.run(bridge(tmp_path, None, 'allow', nous=nous).execute(
        {'app': 'calendar', 'action': 'list_events', 'args': DAY}))
    assert answer['status'] == 'ok'
    data = answer['data']
    assert [row['title'] for row in data['events']] == ['Evento uno'] and is_nous_account(data['events'][0]['account_id'])
    assert [row['source'] for row in data['accounts']] == ['nous'] and data['notes'] == []


def test_after_a_restart_unread_nous_data_is_never_no_account(tmp_path):
    nous_with_data(tmp_path)  # read once: its preferences remember Gmail and Calendar were in use
    runner = Runner()
    later, _ = nous_service(tmp_path, runner)  # IRIS restarted: nothing read yet
    b = bridge(tmp_path, None, 'allow', nous=later)
    status = asyncio.run(b.execute({'app': 'conexiones', 'action': 'status'}))
    assert status['status'] == 'ok' and status['data']['accounts'] == []
    cloud = status['data']['cloud_connectors']['services']
    assert cloud['gmail.read']['unread'] is True and cloud['calendar.read']['unread'] is True
    notes = status['data']['notes']
    assert any('«Actualizar Gmail»' in note and 'no significa que no haya cuenta' in note for note in notes)
    assert any('«Actualizar» en Calendario' in note for note in notes)
    listing = asyncio.run(b.execute({'app': 'mail', 'action': 'list_messages'}))['data']
    assert listing['nous_pending'] is True and listing['messages'] == []
    assert [row['message'] for row in listing['warnings']] == [MAIL_WARNINGS['nous_pending']]  # Correo's own text
    assert any('«Actualizar Gmail»' in note for note in listing['notes'])
    events = asyncio.run(b.execute({'app': 'calendar', 'action': 'list_events', 'args': DAY}))['data']
    assert events['nous_unread'] is True and any('«Actualizar» en Calendario' in note for note in events['notes'])
    # A nacc_ id the AI kept from before the restart is explained the same way.
    kept = asyncio.run(b.execute({'app': 'mail', 'action': 'list_messages', 'args': {'account_id': 'nacc_' + 'a' * 32}}))
    assert kept['status'] == 'unavailable' and kept['data']['code'] == 'account_changed'
    assert any('«Actualizar Gmail»' in note for note in kept['data']['notes'])
    later.set_auto(['calendar.read'])  # it will read by itself: Calendario says so too
    events = asyncio.run(b.execute({'app': 'calendar', 'action': 'list_events', 'args': DAY}))['data']
    assert any(row['code'] == 'nous_pending' for row in events['warnings'])
    assert any('se leerá solo' in note for note in events['notes'])
    assert runner.requests == []


def test_remembered_mail_permission_covers_one_nous_account_only(tmp_path):
    nous, flag, _ = nous_with_data(tmp_path)
    nacc = asyncio.run(nous.mail_cache())['accounts'][0]['id']

    async def run():
        store = CapabilityPermissionStore(tmp_path/'permissions.json')
        owner = _Surface(reply=lambda intent: _ok(intent, permission_confirmed=True, permission_remember=True))
        surfaces = _registry_with_surface('hosts_iris_apps', owner)
        b = AppActionBridge(registry(Google(), nous), surfaces=lambda: surfaces, capabilities=lambda: store)
        owner.bridge = b
        selected = {'app': 'mail', 'action': 'list_messages', 'args': {'account_id': nacc}}
        first = await b.execute(selected)
        assert first['status'] == 'ok' and [row['account_id'] for row in first['data']['messages']] == [nacc]
        assert owner.sent[0]['payload']['permission']['remember_scope']  # offered: one explicit account
        assert store.snapshot()['action_grants']
        sent = len(owner.sent)
        assert (await b.execute(selected))['status'] == 'ok' and len(owner.sent) == sent  # remembered
        await b.execute({'app': 'mail', 'action': 'list_messages', 'args': {'account_id': 'test-account'}})
        assert len(owner.sent) == sent + 2  # another account asks again
        await b.execute({**selected, 'args': {'account_id': nacc, 'query': 'otra búsqueda'}})
        assert len(owner.sent) == sent + 4  # and so does another query
        flag['allowed'] = False  # Permisos blocks cloud connectors: the grant no longer applies
        blocked = await b.execute(selected)
        assert len(owner.sent) == sent + 6 and blocked['status'] != 'ok'
        assert store.evaluate('google.read')['mode'] == 'ask'
    asyncio.run(run())
