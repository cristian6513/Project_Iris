/**
 * Which gestures touch something, and when: her hands each other, or a hand her face or hair.
 * clip_fit.js reads this to put the hands there on bodies that are not IRIS'. The times are read
 * off IRIS doing each clip (how close her fingers come), so a clip that is remade needs its row
 * looked at again.
 *
 *   touch   'hands': her two hands keep the distance they have on IRIS, in the size of her own hands.
 *                    Palm to palm, longer fingers also stay on their own side.
 *           'head':  the hand goes to the same place of her own face or hair.
 *           'heart': the hands take a heart made for ordinary hands. IRIS' own bends the thumb over
 *                    120 degrees and only her skin was made for it.
 *           'front', 'behind': the arms cross, and that hand passes on this side of the other. On
 *                    IRIS they go through each other inside her wide sleeves; bare arms show it.
 *   hand    'left', 'right' or 'both' (all but 'hands' and 'heart')
 *   part    what touches: 'palm', 'fist' (the knuckles), 'tips' (index and middle fingertips) or
 *           'index' (its tip alone)
 *   when    seconds: [starts easing in, there, starts easing out, gone]
 */
const contact = (touch, part, when, hand = 'both') => Object.freeze({ touch, part, hand, when: Object.freeze(when) });

export const GESTURE_CONTACTS = Object.freeze({
    heart: Object.freeze([
        contact('heart', null, [0.55, 0.93, 2.07, 2.4]),
        contact('head', 'fist', [2.0, 2.35, 3.2, 3.65]),
    ]),
    clap: Object.freeze([contact('hands', 'palm', [0.25, 0.75, 1.5, 2.2])]),
    apologize: Object.freeze([contact('hands', 'palm', [0.45, 0.95, 2.05, 2.6])]),
    shy: Object.freeze([contact('front', null, [0.2, 0.7, 2.8, 3.4], 'right')]),
    angry_2: Object.freeze([contact('front', null, [0.6, 1.1, 2.7, 3.2], 'right')]),
    idle_lazy_2: Object.freeze([
        contact('front', null, [0.5, 1.0, 2.6, 3.1], 'left'),
        contact('behind', null, [0.5, 1.0, 2.6, 3.1], 'right'),
    ]),
    idle_waiting: Object.freeze([contact('behind', null, [1.0, 1.6, 5.4, 5.9], 'right')]),
    stretch: Object.freeze([contact('hands', 'palm', [0.3, 0.8, 2.0, 2.7])]),
    scared: Object.freeze([contact('head', 'fist', [0.25, 0.6, 1.3, 1.8], 'left')]),
    think: Object.freeze([contact('head', 'tips', [0.3, 0.75, 2.6, 3.0], 'right')]),
    think_2: Object.freeze([contact('head', 'palm', [0.35, 0.8, 3.05, 3.5], 'right')]),
    hair_touch: Object.freeze([contact('head', 'tips', [0.25, 0.65, 3.4, 3.9], 'right')]),
    idle_yawn: Object.freeze([contact('head', 'palm', [0.45, 0.95, 2.8, 3.3], 'right')]),
    idea: Object.freeze([contact('head', 'index', [0.25, 0.6, 2.0, 2.5], 'right')]),
    wave_cute: Object.freeze([contact('head', 'tips', [0.6, 1.0, 2.05, 2.5], 'right')]),
    wave_flirty_2: Object.freeze([contact('head', 'tips', [1.3, 1.75, 3.2, 3.8], 'right')]),
    attention_3: Object.freeze([contact('head', 'palm', [0.4, 0.8, 1.6, 2.1])]),
    talk: Object.freeze([contact('head', 'palm', [3.6, 4.1, 4.6, 5.1], 'left')]),
    talk_3: Object.freeze([contact('head', 'palm', [0.55, 0.95, 1.1, 1.6])]),
    wave_big_2: Object.freeze([
        contact('head', 'tips', [0.7, 1.15, 1.9, 2.4]),
        contact('hands', 'tips', [0.7, 1.15, 1.9, 2.4]),
    ]),
    dance_3: Object.freeze([
        contact('hands', 'palm', [0.15, 0.4, 0.65, 0.95]),
        contact('hands', 'palm', [1.75, 2.0, 2.1, 2.4]),
        contact('hands', 'palm', [5.75, 6.1, 6.7, 7.05]),
    ]),
});
