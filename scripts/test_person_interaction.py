import unittest
from person_interaction import PersonInteraction


def body(i):
    return dict(track_id=i, bbox=[0, 0, 100, 200], score=.9)


def gesture(i, label='wave'):
    return dict(track_id=i, label=label, confidence=.95, source='test')


class InteractionTests(unittest.TestCase):
    def test_multiple_missing_recovery_timeout_and_reuse(self):
        p = PersonInteraction()
        self.assertEqual(p.update([body(1), body(2)], now=0)['count'], 2)
        p.update([], now=1)
        state = p.update([body(1)], now=1.4)
        self.assertEqual(state['people'][0]['session_id'], 1)
        self.assertAlmostEqual(state['people'][0]['dwell_seconds'], 1.4)
        p.update([], now=1.6)
        self.assertEqual(p.snapshot()['count'], 1)
        p.update([], now=3)
        state = p.update([body(1)], now=3.1)
        self.assertEqual(state['people'][0]['session_id'], 3)
        leaves = [e for e in p.events_after()['events'] if e['type'] == 'leave']
        self.assertEqual([e['track_id'] for e in leaves], [2, 1])
        self.assertEqual(leaves[1]['reason'], 'timeout')
        self.assertAlmostEqual(leaves[1]['dwell_seconds'], 1.4)

    def test_gesture_confirmation_reset_and_cooldown(self):
        p = PersonInteraction(gesture_frames=2, gesture_cooldown=1)
        p.update([body(1)], [gesture(1)], now=0)
        p.update([body(1)], [], now=.1)
        p.update([body(1)], [gesture(1)], now=.2)
        p.update([body(1)], [gesture(1), gesture(1)], now=.3)
        self.assertEqual(len([e for e in p.events_after()['events'] if e['type']=='gesture']), 1)
        p.update([body(1)], [gesture(1)], now=.4)
        p.update([body(1)], [gesture(1)], now=.5)
        p.update([body(1)], [gesture(1)], now=1.3)
        self.assertEqual(len([e for e in p.events_after()['events'] if e['type']=='gesture']), 2)
        p.update([], [gesture(1)], now=1.4)
        self.assertEqual(p.sessions[('int', 1)]['confirmations'], 0)

    def test_capacity_cursor_and_mode_reset(self):
        p = PersonInteraction(max_sessions=2, max_events=3)
        p.update([body(1), body(2), body(3)], now=0)
        self.assertEqual(p.snapshot()['count'], 2)
        p.reset('mode_changed', now=1)
        p.update([body(1)], now=2)
        events = p.events_after(0)
        self.assertTrue(events['truncated'])
        self.assertEqual([e['id'] for e in events['events']], [3,4,5])
        self.assertEqual(events['events'][0]['reason'], 'mode_changed')
        self.assertEqual(p.events_after(4)['events'][0]['type'], 'enter')
        self.assertTrue(p.events_after(100)['cursor_ahead'])
        self.assertEqual(p.snapshot()['people'][0]['session_id'], 3)

    def test_low_confidence_and_unknown_do_not_emit(self):
        p=PersonInteraction(gesture_frames=2)
        for i in range(4):p.update([body(1)],[dict(track_id=1,label='Palm',confidence=.55)],now=i)
        for i in range(4,8):p.update([body(1)],[dict(track_id=1,label='Unknown',confidence=.999)],now=i)
        self.assertEqual([e for e in p.events_after()['events'] if e['type']=='gesture'],[])
        for i in range(8,10):p.update([body(1)],[gesture(1,'Palm')],now=i)
        self.assertEqual(len([e for e in p.events_after()['events'] if e['type']=='gesture']),1)

    def test_no_aliasing_and_monotonic_clock(self):
        p = PersonInteraction()
        box = [1,2,3,4]
        p.update([dict(track_id=1,bbox=box)], now=2)
        box[0]=99
        snapshot=p.snapshot(); snapshot['people'][0]['bbox'][0]=88
        self.assertEqual(p.snapshot()['people'][0]['bbox'][0], 1)
        with self.assertRaises(ValueError): p.update(now=1)
        with self.assertRaises(ValueError): p.update(now=float('nan'))
        with self.assertRaises(ValueError): p.events_after(-1)


if __name__ == '__main__':
    unittest.main()
