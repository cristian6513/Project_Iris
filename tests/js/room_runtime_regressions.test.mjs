import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {RoomAtmosphere} from '../../face/js/room_atmosphere.js';

// Exercise actual method bodies without booting Core, WebGL, audio or sensors.
async function method(file, name, dependencies = {}) {
    const source = await readFile(new URL('../../face/js/' + file, import.meta.url), 'utf8');
    const block = source.match(new RegExp('^    ' + name + '\\([^]*?^    \\}', 'm'))?.[0];
    assert.ok(block, name + ' must exist');
    return new Function(...Object.keys(dependencies), 'return ({' + block.trim() + '})')(...Object.values(dependencies))[name];
}
function vector(x = 0, y = 0, z = 0) {
    return {x,y,z,set(x,y,z){Object.assign(this,{x,y,z});return this;},copy(v){return this.set(v.x,v.y,v.z);}};
}

test('Hermes activity respects the manual atmosphere, including after its transition', async () => {
    const light = {intensity:0.58,color:{set(){}},distance:3};
    const atmosphere = new RoomAtmosphere({storage:()=>null});
    atmosphere.register(light,'desk');
    atmosphere.setMode('night',{immediate:true});
    const room = {getObject:()=>light,setLightIntensity:(l,v)=>atmosphere.setBaseIntensity(l,v)};
    const apply = await method('hermes_activity.js','_applyMonitorMaterials',{STATE_META:{idle:{glow:1},thinking:{glow:2}}});
    const state = {_monitorMeshes:[],room,state:'thinking'};
    apply.call(state);
    assert.equal(light.intensity,1.28*0.3);
    state.state='idle';apply.call(state);
    assert.equal(light.intensity,0.72*0.3);
    atmosphere.setMode('original',{immediate:true});
    assert.equal(light.intensity,0.72);
    // Older/mock rooms remain supported.
    delete room.setLightIntensity;state.state='thinking';apply.call(state);
    assert.equal(light.intensity,1.28);
});

// Leaving Explorar used to cancel her trip and put her back in the middle of the room: a bare
// root snap that yanked her hair and clothes. Now it only changes the camera.
test('leaving Explorar leaves her where she is, walk included, and the camera goes to her spot', async () => {
    const toggle = await method('app.js','_toggleInspectorMode',{document:{getElementById:()=>null}});
    const events=[];
    const view={position:[-1.6,0.6,4.05],target:[-2.58,-0.34,1.6]};
    const trip={elapsed:400};
    const group={position:vector(-2.6,-0.5,1.3),rotation:vector(0,1.2,0)};
    const state={inspectorMode:true,inspectPresetTransition:{},camera:{position:vector(),lookAt(){},updateProjectionMatrix(){}},
        avatarManager:{avatar:{group,settleSprings(){events.push('settle');}}},
        sceneActions:{hotspotTransition:trip,framedSpot:()=>({view}),
            reset(){events.push('reset');},dropProps(){events.push('drop');}},
        idle:{resetRoomPlacement(){events.push('recentre');}},
        roomRoutines:{step:{order:'lie_bed',kind:'rest',until:Infinity}},
        conversationCamera:{reset(spot){events.push(['camera',spot]);}},
        speechAnimator:{_talking:true},
        _setInspectPresetHudVisible(){},_setActiveInspectPresetButton(){},_setActiveRoomActionButton(){}};
    toggle.call(state);
    assert.deepEqual(events,[['camera',view]],'nothing but the camera');
    assert.deepEqual([group.position.x,group.position.y,group.position.z],[-2.6,-0.5,1.3]);
    assert.equal(group.rotation.y,1.2);
    assert.equal(state.sceneActions.hotspotTransition,trip,'a walk under way goes on to its end');
    assert.deepEqual(state.roomRoutines.step,{order:'lie_bed',kind:'rest',until:Infinity});
    assert.equal(state.inspectorMode,false);
    assert.equal(state.inspectPresetTransition,null);

    // Away from any spot (or with no room at all) the camera goes home.
    events.length=0;state.inspectorMode=true;state.sceneActions.framedSpot=()=>null;
    toggle.call(state);
    assert.deepEqual(events,[['camera',undefined]]);
    events.length=0;state.inspectorMode=true;delete state.sceneActions;
    toggle.call(state);
    assert.deepEqual(events,[['camera',undefined]]);
});

// The only root snaps left are the jumps in a line of light, whose landing settles her springs
// and puts down what she holds. A bare snap anywhere else yanks her hair and clothes.
test('only a jump in a line of light snaps her root back to the middle of the room', async () => {
    const {readdir} = await import('node:fs/promises');
    const dirs = ['../../face/js/','../../face/companion/'];
    const callers = [];
    for (const dir of dirs) {
        for (const name of await readdir(new URL(dir, import.meta.url))) {
            if (!name.endsWith('.js')) continue;
            const text = await readFile(new URL(dir + name, import.meta.url), 'utf8');
            if (/\.resetRoomPlacement\?*\.?\(/.test(text)) callers.push(name);
        }
    }
    assert.deepEqual(callers,['scene_actions.js']);
    const source = await readFile(new URL('../../face/js/scene_actions.js', import.meta.url), 'utf8');
    const lands = ['teleportHome','_lightIn','_lightOut'].map((name) => {
        const block = source.match(new RegExp('^    ' + name + '\\([^]*?^    \\}', 'm'))?.[0] ?? '';
        assert.match(block, /resetRoomPlacement/, name);
        assert.match(block, /this\._props\?\.drop\(\)/, name + ' puts down what she holds');
        return block;
    });
    const all = source.match(/resetRoomPlacement\?*\.?\(/g).length;
    assert.equal(all, lands.reduce((n, block) => n + block.match(/resetRoomPlacement\?*\.?\(/g).length, 0));
    // Each of them lands through the light (or its fallback), which settles her springs after.
    assert.match(source, /teleportHome\(\)[^]*?settle: \(\) => avatar\.settleSprings\?\.\(\)/);
    assert.match(source, /_lightIn\([^)]*\) \{\s*return this\._inLight\(/);
    assert.match(source, /_lightOut\(then\) \{\s*return this\._inLight\(/);
});

test('without the light a jump still lands first and settles her springs after', async () => {
    const inLight = await method('scene_actions.js','_inLight');
    const events = [];
    const state = {avatar:{avatar:{vrm:{},group:{},settleSprings(){events.push('settle');}}},
        _canUseLight:()=>false,teleportEffect:{start(){events.push('light');return true;}}};
    assert.equal(inLight.call(state,()=>events.push('land')),true);
    assert.deepEqual(events,['land','settle']);
});

test('recentring a seated pose restores its standing height without replaying its return', async () => {
    const reset = await method('idle_system.js','resetRoomPlacement');
    const group={position:vector(-3,-0.5,1),rotation:vector(0.1,2,0.2)};
    const calls=[];
    const state={avatar:{avatar:{group,restYaw:Math.PI}},currentPose:'pc_seated_idle',
        _savedPosition:vector(-3,0.035,1),_savedRotation:vector(),_returnFromPos:vector(),_returnFromRot:vector(),
        _returningToIdle:true,_manualPoseActive:true,_vrmaExternalClip:'pc_seated_idle',_animationTransitionRemaining:0,
        _snapshotBonesForReturn(){calls.push('bones');},_detachVrmaFinishedHandler(){calls.push('detach');},
        _returnToIdleClipAfterGesture(){this._vrmaExternalClip=null;calls.push('idle');},
        _setAnimationBlinkSuppressed(v){calls.push(v);},resume(){this.paused=false;}};
    assert.equal(reset.call(state,{paused:true}),true);
    assert.deepEqual([group.position.x,group.position.y,group.position.z],[0,0.035,0]);
    assert.deepEqual([group.rotation.x,group.rotation.y,group.rotation.z],[0,Math.PI,0]);
    assert.equal(state.currentPose,null);assert.equal(state._returningToIdle,false);
    assert.equal(state._manualPoseActive,false);assert.equal(state._vrmaExternalClip,null);
    assert.equal(state.paused,true);assert.ok(calls.includes('detach'));assert.ok(calls.includes('bones'));
    for (const axis of ['x','y','z']) assert.equal(state._savedPosition[axis],group.position[axis]);
    assert.equal(reset.call({avatar:null}),false);
});

test('a full Room reset clears movement, delayed callbacks and walk bounce exactly once', async () => {
    const cleared=[];
    const reset=await method('scene_actions.js','reset',{clearTimeout:id=>cleared.push(id)});
    const group={position:vector(1,0.045,2)};
    const state={avatar:{avatar:{group}},actionTimer:42,hotspotTransition:{},isMoving:true,
        _lastBounce:0.01,_walkBlend:0.8,_walkPhase:2,
        _clearAllEffects(){},_deactivateAll(){},_clearActionLookAt(){}};
    reset.call(state,{clearLocomotion:true});
    assert.ok(Math.abs(group.position.y-0.035)<1e-9);
    assert.equal(state.hotspotTransition,null);assert.equal(state.isMoving,false);
    assert.equal(state._walkBlend,0);assert.equal(state._walkPhase,0);assert.equal(state._lastBounce,0);
    assert.equal(state.actionTimer,null);assert.deepEqual(cleared,[42]);
    reset.call(state,{clearLocomotion:true});assert.deepEqual(cleared,[42]);
    assert.ok(Math.abs(group.position.y-0.035)<1e-9);
});
