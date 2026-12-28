"""Reglas del huerto con el backend real, pasando por la emulación de Core."""
import json
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from helpers import T0, make_core, plant  # noqa: E402
from core_emulator import wire_size  # noqa: E402


def plot(state, n):
    return state['plots'][n - 1]


class StartTests(unittest.TestCase):
    def test_initial_state(self):
        core = make_core()
        s = core.call('get_state', {})
        self.assertTrue(s['ok'])
        self.assertEqual(s['coins'], 30)
        self.assertEqual(s['seeds']['chispa'], 3)
        self.assertEqual(len(s['plots']), 6)
        self.assertEqual(s['empty_count'], 6)
        self.assertTrue(s['iris']['care_available'])
        self.assertEqual([c['id'] for c in s['crops']], ['chispa', 'lunabaya', 'azucena', 'nubecilla', 'aurora', 'campanilla', 'cristalina'])
        self.assertEqual([u['id'] for u in s['upgrade_catalog']], ['aspersor', 'cesta', 'semillero'])

    def test_get_state_does_not_write(self):
        core = make_core()
        core.call('get_state', {})
        self.assertFalse((core.data_dir / 'huerto.json').exists())


class GrowthTests(unittest.TestCase):
    def test_plant_grow_harvest_sell(self):
        core = make_core()
        r = plant(core, 1, 'chispa')
        self.assertTrue(r['ok'], r)
        self.assertEqual(r['seeds']['chispa'], 2)
        p = plot(r, 1)
        self.assertEqual((p['crop'], p['stage'], p['remaining_s'], p['ready']), ('chispa', 'semilla', 120, False))
        core.advance(30)
        self.assertEqual(plot(core.call('get_state', {}), 1)['stage'], 'brote')
        core.advance(60)
        self.assertEqual(plot(core.call('get_state', {}), 1)['stage'], 'creciendo')
        core.advance(10)
        self.assertEqual(plot(core.call('get_state', {}), 1)['stage'], 'casi')
        r = core.call('harvest', {'plot': 1, 'by': 'persona'})
        self.assertEqual(r['error'], 'aun_no_madura')
        core.advance(20)
        s = core.call('get_state', {})
        self.assertTrue(plot(s, 1)['ready'])
        self.assertEqual(plot(s, 1)['stage'], 'lista')
        r = core.call('harvest', {'plot': 1, 'by': 'persona'})
        self.assertTrue(r['ok'])
        self.assertEqual(r['basket']['chispa'], 1)
        self.assertEqual(plot(r, 1)['crop'], '')
        r = core.call('sell', {'crop': 'chispa', 'amount': 1})
        self.assertEqual(r['coins'], 37)
        self.assertEqual(r['basket']['chispa'], 0)

    def test_growth_continues_while_closed(self):
        core = make_core()
        plant(core, 2, 'chispa')
        core.advance(3600)  # nadie mira durante una hora
        s = core.call('get_state', {})
        self.assertTrue(plot(s, 2)['ready'])
        self.assertEqual(s['ready_count'], 1)

    def test_water_shortens_remaining_once(self):
        core = make_core()
        plant(core, 1, 'chispa')
        core.advance(20)  # faltan 100 s
        r = core.call('water', {'plot': 1, 'by': 'persona'})
        self.assertTrue(r['ok'])
        self.assertEqual(plot(r, 1)['remaining_s'], 75)
        self.assertTrue(plot(r, 1)['watered'])
        self.assertEqual(core.call('water', {'plot': 1, 'by': 'persona'})['error'], 'ya_regada')
        self.assertEqual(core.call('water', {'plot': 0, 'by': 'persona'})['error'], 'nada_que_regar')
        self.assertEqual(core.call('water', {'plot': 3, 'by': 'persona'})['error'], 'parcela_vacia')

    def test_harvest_all(self):
        core = make_core()
        for n in (1, 2, 3):
            plant(core, n, 'chispa')
        self.assertEqual(core.call('harvest', {'plot': 0, 'by': 'persona'})['error'], 'nada_listo')
        core.advance(121)
        r = core.call('harvest', {'plot': 0, 'by': 'persona'})
        self.assertTrue(r['ok'])
        self.assertEqual(r['harvested_now'], {'chispa': 3})
        self.assertEqual(r['basket']['chispa'], 3)
        self.assertEqual(r['empty_count'], 6)

    def test_plant_errors(self):
        core = make_core()
        self.assertEqual(plant(core, 7, 'chispa')['error'], 'parcela_invalida')
        self.assertEqual(plant(core, 0, 'chispa')['error'], 'parcela_invalida')
        self.assertEqual(plant(core, 1, 'tomate')['error'], 'cultivo_desconocido')
        self.assertEqual(plant(core, 1, 'lunabaya')['error'], 'sin_semillas')
        plant(core, 1, 'chispa')
        self.assertEqual(plant(core, 1, 'chispa')['error'], 'parcela_ocupada')
        # un error no cambia nada guardado
        s = core.call('get_state', {})
        self.assertEqual(s['seeds']['chispa'], 2)


class ShopTests(unittest.TestCase):
    def test_buy_seeds_and_limits(self):
        core = make_core()
        r = core.call('buy_seeds', {'crop': 'lunabaya', 'amount': 2})
        self.assertTrue(r['ok'])
        self.assertEqual((r['coins'], r['seeds']['lunabaya']), (10, 2))
        self.assertEqual(core.call('buy_seeds', {'crop': 'lunabaya', 'amount': 2})['error'], 'monedas_insuficientes')
        self.assertEqual(core.call('buy_seeds', {'crop': 'lunabaya', 'amount': 0})['error'], 'cantidad_invalida')
        self.assertEqual(core.call('buy_seeds', {'crop': 'lunabaya', 'amount': 100})['error'], 'cantidad_invalida')
        self.assertEqual(core.call('sell', {'crop': 'chispa', 'amount': 1})['error'], 'no_tienes')
        self.assertEqual(core.call('buy_seeds', {'crop': 'x', 'amount': 1})['error'], 'cultivo_desconocido')

    def test_reset(self):
        core = make_core()
        plant(core, 1, 'chispa')
        r = core.call('reset', {})
        self.assertTrue(r['ok'])
        self.assertEqual(r['empty_count'], 6)
        self.assertEqual(r['coins'], 30)


def give(core, **basket):
    """Pone cosechas en la cesta editando el archivo (atajo de prueba)."""
    core.call('buy_seeds', {'crop': 'chispa', 'amount': 1})  # fuerza un guardado
    path = core.data_dir / 'huerto.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    for k, v in basket.items():
        data['basket'][k] = v
    path.write_text(json.dumps(data), encoding='utf-8')


class UpgradeTests(unittest.TestCase):
    def test_upgrade_costs_and_requirements(self):
        core = make_core()
        self.assertEqual(core.call('buy_upgrade', {'upgrade': 'aspersor'})['error'], 'faltan_cosechas')
        self.assertEqual(core.call('buy_upgrade', {'upgrade': 'nube'})['error'], 'mejora_desconocida')
        give(core, nubecilla=3, campanilla=2)
        self.assertEqual(core.call('buy_upgrade', {'upgrade': 'semillero'})['error'], 'requiere_otra')

    def test_aspersor_waters_new_and_growing(self):
        core = make_core()
        plant(core, 1, 'chispa')
        give(core, chispa=5, lunabaya=2)
        r = core.call('buy_upgrade', {'upgrade': 'aspersor'})
        self.assertTrue(r['ok'], r)
        self.assertTrue(r['upgrades']['aspersor'])
        self.assertTrue(plot(r, 1)['watered'])
        self.assertEqual(r['basket']['chispa'], 0)
        r = plant(core, 2, 'chispa')
        self.assertTrue(plot(r, 2)['watered'])
        self.assertEqual(plot(r, 2)['remaining_s'], 90)
        self.assertEqual(core.call('buy_upgrade', {'upgrade': 'aspersor'})['error'], 'ya_la_tienes')

    def test_cesta_and_semillero_cycle(self):
        core = make_core()
        give(core, lunabaya=6, nubecilla=5, campanilla=2)
        self.assertTrue(core.call('buy_upgrade', {'upgrade': 'cesta'})['ok'])
        self.assertTrue(core.call('buy_upgrade', {'upgrade': 'semillero'})['ok'])
        s = core.call('get_state', {})
        start_basket = s['basket']['chispa']
        seeds = s['seeds']['chispa']
        plant(core, 1, 'chispa')  # quedan seeds-1 semillas para replantar
        core.advance(120 * 10)   # diez ciclos de chispa
        s = core.call('get_state', {})
        # recoge la primera y replanta mientras quedan semillas
        collected = s['basket']['chispa'] - start_basket
        self.assertEqual(collected, seeds)
        self.assertEqual(s['seeds']['chispa'], 0)
        self.assertEqual(plot(s, 1)['crop'], '')
        self.assertEqual(s['auto_collected']['chispa'], seeds)
        # leer otra vez da lo mismo (determinista sin guardar)
        self.assertEqual(core.call('get_state', {})['basket'], s['basket'])

    def test_auto_counter_clears_when_person_acts(self):
        core = make_core()
        give(core, lunabaya=6, nubecilla=2)
        core.call('buy_upgrade', {'upgrade': 'cesta'})
        plant(core, 1, 'chispa')
        core.advance(200)
        self.assertEqual(core.call('get_state', {})['auto_collected']['chispa'], 1)
        plant(core, 2, 'chispa')
        self.assertEqual(core.call('get_state', {})['auto_collected']['chispa'], 0)


class IrisCareTests(unittest.TestCase):
    def test_daily_care_once(self):
        core = make_core(caller='iris')
        plant(core, 1, 'chispa')
        core.advance(20)
        r = core.call('iris_cuidar', {'nota': 'Las chispas brillan más con rocío.'})
        self.assertTrue(r['ok'], r)
        self.assertEqual(r['cared_plots'], [1])
        self.assertEqual(plot(r, 1)['remaining_s'], 85)
        self.assertTrue(plot(r, 1)['iris'])
        self.assertEqual(r['seeds']['lunabaya'], 2)
        self.assertFalse(r['iris']['care_available'])
        self.assertEqual(r['iris']['notes'][-1]['kind'], 'cuidado')
        self.assertEqual(core.call('iris_cuidar', {'nota': ''})['error'], 'ya_cuidado_hoy')
        core.advance(36 * 3600)
        self.assertTrue(core.call('iris_cuidar', {'nota': ''})['ok'])

    def test_notes_are_trimmed_and_capped(self):
        core = make_core(caller='iris')
        for i in range(8):
            core.call('dejar_nota', {'texto': 'nota %d 🌱' % i + ' ' + 'x' * 400})
        s = core.call('get_state', {})
        self.assertEqual(len(s['iris']['notes']), 5)
        self.assertTrue(all(len(n['text']) <= 200 for n in s['iris']['notes']))
        self.assertEqual(core.call('dejar_nota', {'texto': '   '})['error'], 'nota_vacia')

    def test_iris_plants_only_with_existing_seeds(self):
        core = make_core(caller='iris')
        self.assertEqual(plant(core, 1, 'lunabaya')['error'], 'sin_semillas')
        r = plant(core, 1, 'chispa')
        self.assertTrue(r['ok'])
        self.assertEqual(r['coins'], 30)  # Iris no gasta monedas
        self.assertIn('Iris sembró', r['message'])


def seeds(core, **kw):
    """Compra semillas con monedas de sobra (atajo de prueba)."""
    path = core.data_dir / 'huerto.json'
    core.call('buy_seeds', {'crop': 'chispa', 'amount': 1}, 'ui')  # fuerza un guardado
    data = json.loads(path.read_text(encoding='utf-8'))
    for k, v in kw.items():
        data['seeds'][k] = v
    path.write_text(json.dumps(data), encoding='utf-8')


class NoticeTests(unittest.TestCase):
    def test_only_long_crops_get_notices(self):
        core = make_core()
        s = core.call('get_state', {})
        self.assertEqual({c['id']: c['notice'] for c in s['crops']},
                         {'azucena': True, 'aurora': True, 'chispa': False, 'lunabaya': False, 'nubecilla': True, 'campanilla': True, 'cristalina': True})
        seeds(core, lunabaya=1, nubecilla=1, campanilla=1, cristalina=1)
        plant(core, 1, 'chispa')
        plant(core, 2, 'lunabaya')
        self.assertEqual(core.notices, {})
        self.assertEqual(core.notice_log, [])  # ni siquiera una cancelación
        plant(core, 3, 'nubecilla')
        plant(core, 4, 'campanilla')
        plant(core, 5, 'cristalina')
        self.assertEqual(sorted(core.notices), ['parcela_3', 'parcela_4', 'parcela_5'])
        s = core.call('get_state', {})
        self.assertEqual([p['notice'] for p in s['plots']], [False, False, True, True, True, False])

    def test_plant_schedules_and_harvest_cancels(self):
        core = make_core()
        seeds(core, nubecilla=1)
        plant(core, 3, 'nubecilla')
        n = core.notices['parcela_3']
        self.assertEqual(n['at'], (T0 + 2_400_000) // 1000)
        self.assertIn('Nubecilla', n['text'])
        self.assertIn('parcela 3', n['text'])
        core.advance(2401)
        core.call('harvest', {'plot': 3, 'by': 'persona'})
        self.assertNotIn('parcela_3', core.notices)

    def test_fast_replant_cancels_old_key(self):
        core = make_core()
        seeds(core, nubecilla=1)
        plant(core, 2, 'nubecilla')
        core.advance(2401)
        core.call('harvest', {'plot': 2, 'by': 'persona'})
        # el aviso ya se entregó; volver a sembrar algo rápido no pide uno nuevo
        core.notices['parcela_2'] = {'title': 'x', 'text': 'x', 'at': 1}  # simula uno viejo
        core.notice_log.clear()
        plant(core, 2, 'chispa')
        self.assertEqual(core.notice_log, [])
        # con un aviso futuro todavía pedido, sembrar rápido encima lo cancela
        state = json.loads((core.data_dir / 'huerto.json').read_text(encoding='utf-8'))
        state['notice_plots'] = [2]
        state['plots'][1] = {'crop': '', 'planted_ms': 0, 'ready_ms': 0, 'watered': False, 'iris': False}
        (core.data_dir / 'huerto.json').write_text(json.dumps(state), encoding='utf-8')
        plant(core, 2, 'chispa')
        self.assertEqual(core.notice_log, [('cancelled', 'parcela_2')])

    def test_due_while_closed(self):
        core = make_core()
        seeds(core, nubecilla=1)
        plant(core, 1, 'nubecilla')
        core.advance(2399)
        self.assertEqual(core.due_notices(), {})
        core.advance(2)  # sin ninguna llamada: lo entregaría Core
        self.assertIn('parcela_1', core.due_notices())

    def test_water_and_care_reschedule(self):
        core = make_core(caller='iris')
        seeds(core, campanilla=1)
        plant(core, 1, 'campanilla')
        at0 = core.notices['parcela_1']['at']
        core.call('water', {'plot': 1, 'by': 'iris'})
        at1 = core.notices['parcela_1']['at']
        self.assertLess(at1, at0)
        core.call('iris_cuidar', {'nota': ''})
        self.assertLess(core.notices['parcela_1']['at'], at1)
        self.assertEqual([e for e in core.notice_log if e[0] == 'scheduled'], [('scheduled', 'parcela_1')] * 3)

    def test_cesta_cancels_all(self):
        core = make_core()
        seeds(core, nubecilla=2)
        plant(core, 1, 'nubecilla')
        give(core, lunabaya=6, nubecilla=2)
        r = core.call('buy_upgrade', {'upgrade': 'cesta'})
        self.assertTrue(r['ok'])
        self.assertEqual(core.notices, {})
        plant(core, 2, 'nubecilla')
        self.assertEqual(core.notices, {})

    def test_reset_cancels_all(self):
        core = make_core()
        seeds(core, nubecilla=2)
        plant(core, 1, 'nubecilla')
        plant(core, 2, 'nubecilla')
        plant(core, 3, 'chispa')
        core.notice_log.clear()
        core.call('reset', {})
        self.assertEqual(core.notices, {})
        self.assertEqual(sorted(core.notice_log), [('cancelled', 'parcela_1'), ('cancelled', 'parcela_2')])

    def test_old_state_without_notice_list(self):
        core = make_core()
        seeds(core, nubecilla=1)
        plant(core, 1, 'chispa')
        plant(core, 2, 'nubecilla')
        path = core.data_dir / 'huerto.json'
        data = json.loads(path.read_text(encoding='utf-8'))
        del data['notice_plots']  # archivo de 0.1.0
        path.write_text(json.dumps(data), encoding='utf-8')
        core.advance(121)
        core.notice_log.clear()
        core.call('harvest', {'plot': 1, 'by': 'persona'})  # 0.1.0 pudo pedirlo: se cancela
        self.assertEqual(core.notice_log, [('cancelled', 'parcela_1')])
        self.assertTrue(plot(core.call('get_state', {}), 2)['notice'])

    def test_no_notices_without_caller(self):
        core = make_core(caller=None)  # Iris QA15–QA17
        seeds(core, nubecilla=1)
        r = plant(core, 1, 'nubecilla', by='persona', caller=None)
        self.assertTrue(r['ok'])
        self.assertEqual(core.notices, {})
        self.assertEqual(core.notice_log, [])

    def test_notice_stays_within_core_limits(self):
        core = make_core()
        seeds(core, nubecilla=6)
        for n in range(1, 7):
            plant(core, n, 'nubecilla')
        self.assertEqual(len(core.notices), 6)
        self.assertTrue(all(k.startswith('parcela_') for k in core.notices))
        self.assertTrue(all(e[0] == 'scheduled' for e in core.notice_log))
        core.advance(2401)
        r = core.call('harvest', {'plot': 0, 'by': 'persona'})
        self.assertTrue(r['ok'])
        self.assertEqual(core.notices, {})


class NoticeQuotaTests(unittest.TestCase):
    """IRIS admite 30 avisos NUEVOS por hora y app (mover uno futuro no cuenta)."""

    def play_fast_session(self, core, minutes):
        """Juega como enseña el huerto: Chispa en las 6 parcelas, regar,
        cosechar y volver a sembrar cada vez que madura."""
        seeds(core, chispa=999)
        for n in range(1, 7):
            plant(core, n, 'chispa')
            core.call('water', {'plot': n, 'by': 'persona'})
        plantings = 6
        for _ in range(minutes * 2):         # cada 30 s
            core.advance(30)
            s = core.call('get_state', {})
            for p in s['plots']:
                if p['ready']:
                    core.call('harvest', {'plot': p['plot'], 'by': 'persona'})
                    plant(core, p['plot'], 'chispa')
                    core.call('water', {'plot': p['plot'], 'by': 'persona'})
                    plantings += 1
        return plantings

    def test_quota_is_emulated(self):
        core = make_core()
        core.notice_quota = 2
        seeds(core, nubecilla=3)
        for n in (1, 2, 3):
            plant(core, n, 'nubecilla')
        self.assertEqual(sorted(core.notices), ['parcela_1', 'parcela_2'])
        self.assertIn(('quota', 'parcela_3'), core.notice_log)
        core.call('water', {'plot': 1, 'by': 'persona'})  # mover uno futuro no cuenta
        self.assertEqual(core.notice_log[-1], ('scheduled', 'parcela_1'))

    def test_realistic_session_keeps_the_important_notice(self):
        """El caso del informe: 13 min con Chispa y, antes de irse, una Nubecilla."""
        core = make_core()
        plantings = self.play_fast_session(core, 13)
        self.assertGreater(plantings, 30, 'la sesión rápida habría agotado la cuota en 0.1.0')
        self.assertEqual(core.notices, {})
        self.assertEqual(core.notice_log, [])  # ni un solo aviso gastado
        seeds(core, nubecilla=1)
        core.advance(120)
        core.call('harvest', {'plot': 0, 'by': 'persona'})
        plant(core, 1, 'nubecilla')          # minuto 13
        self.assertIn('parcela_1', core.notices)
        self.assertNotIn('quota', [e[0] for e in core.notice_log])

    def test_long_crops_stay_under_quota_for_hours(self):
        """Peor caso con cultivos largos: Nubecilla con Lluvia de bolsillo en las
        6 parcelas, cosechando y volviendo a sembrar en cuanto madura, durante 3 h."""
        core = make_core()
        seeds(core, nubecilla=999)
        give(core, chispa=5, lunabaya=2)
        self.assertTrue(core.call('buy_upgrade', {'upgrade': 'aspersor'})['ok'])
        for n in range(1, 7):
            plant(core, n, 'nubecilla')
        for _ in range(3 * 60):              # cada minuto, 3 horas
            core.advance(60)
            s = core.call('get_state', {})
            for p in s['plots']:
                if p['ready']:
                    core.call('harvest', {'plot': p['plot'], 'by': 'persona'})
                    plant(core, p['plot'], 'nubecilla')
        self.assertNotIn('quota', [e[0] for e in core.notice_log])
        self.assertGreater(sum(1 for e in core.notice_log if e[0] == 'scheduled'), 30)


class RobustnessTests(unittest.TestCase):
    def test_corrupt_file_starts_fresh(self):
        core = make_core()
        (core.data_dir / 'huerto.json').write_text('{no es json', encoding='utf-8')
        s = core.call('get_state', {})
        self.assertTrue(s['ok'])
        self.assertEqual(s['coins'], 30)

    def test_bad_values_are_sanitized(self):
        core = make_core()
        bad = {'version': 1, 'coins': -5, 'plots': [{'crop': 'tomate'}] * 9, 'seeds': {'chispa': 'mucho'},
               'basket': [], 'upgrades': {'cesta': 'si'}, 'notes': 'x'}
        (core.data_dir / 'huerto.json').write_text(json.dumps(bad), encoding='utf-8')
        s = core.call('get_state', {})
        self.assertTrue(s['ok'])
        self.assertEqual(len(s['plots']), 6)
        self.assertGreaterEqual(s['coins'], 0)
        self.assertTrue(all(p['crop'] == '' for p in s['plots']))

    def test_real_timestamps_survive_reload(self):
        core = make_core(clock=1_800_000_000_123)
        plant(core, 1, 'chispa')
        raw = json.loads((core.data_dir / 'huerto.json').read_text(encoding='utf-8'))
        self.assertEqual(raw['plots'][0]['planted_ms'], 1_800_000_000_123)
        self.assertEqual(plot(core.call('get_state', {}), 1)['remaining_s'], 120)

    def test_persistence_between_cores(self):
        core = make_core()
        plant(core, 4, 'chispa')
        from core_emulator import Core
        other = Core(core.data_dir, caller='ui')
        other.set_clock(T0 + 1000)
        self.assertEqual(plot(other.call('get_state', {}), 4)['crop'], 'chispa')

    def test_result_size_well_under_limit(self):
        core = make_core(caller='iris')
        for i in range(5):
            core.call('dejar_nota', {'texto': '🌱' * 300})
        s = core.call('get_state', {})
        # peor caso: 5 notas de 200 emojis (12 bytes cada uno con ensure_ascii)
        self.assertLess(wire_size(s), 20 * 1024)

    def test_bool_is_not_an_integer(self):
        core = make_core()
        from core_emulator import CoreRejected
        with self.assertRaises(CoreRejected):
            core.call('water', {'plot': True, 'by': 'persona'})
        # sin Core, el backend también lo rechaza
        import types
        with self.assertRaises(ValueError):
            core.backend.handle('water', {'plot': True, 'by': 'persona'}, types.SimpleNamespace(data_dir=core.data_dir))

    def test_unknown_action(self):
        core = make_core()
        import types
        with self.assertRaises(ValueError):
            core.backend.handle('nada', {}, types.SimpleNamespace(data_dir=core.data_dir))


if __name__ == '__main__':
    unittest.main()
