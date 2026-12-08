// @vitest-environment jsdom
import { afterEach, beforeEach, expect, test, vi } from 'vitest';

const harness = vi.hoisted(() => ({ render: vi.fn(), load: vi.fn(), dispose: vi.fn(), resize: vi.fn() }));

vi.mock('three', async importOriginal => {
  const three = await importOriginal();
  class TestRenderer {
    domElement = document.createElement('canvas');
    shadowMap = {};
    setPixelRatio() {}
    setSize = harness.resize;
    render = harness.render;
    dispose = harness.dispose;
    setAnimationLoop(callback) { harness.frame = callback; }
  }
  return { ...three, WebGLRenderer: TestRenderer };
});

vi.mock('three/addons/loaders/GLTFLoader.js', () => ({
  GLTFLoader: class TestLoader { load = harness.load; },
}));

import { BoxGeometry, Mesh, MeshStandardMaterial, Group } from 'three';
import { createStationScene } from '../src/station/scene.js';

beforeEach(() => {
  vi.clearAllMocks();
  harness.resizeObserver = { observe: vi.fn(), disconnect: vi.fn() };
  vi.stubGlobal('ResizeObserver', function Observer() { return harness.resizeObserver; });
});

afterEach(() => vi.unstubAllGlobals());

test('positions a vehicle by its visit phase and releases scene resources', () => {
  const platform = new Group();
  const geometry = new BoxGeometry(42, 1, 23);
  const material = new MeshStandardMaterial();
  const mesh = new Mesh(geometry, material);
  platform.add(mesh);
  const releasedGeometry = vi.spyOn(geometry, 'dispose');
  const releasedMaterial = vi.spyOn(material, 'dispose');
  harness.load.mockImplementation((_url, loaded) => loaded({ scene: platform }));

  let seconds = 0;
  const host = document.createElement('div');
  Object.defineProperties(host, { clientWidth: { value: 800 }, clientHeight: { value: 350 } });
  const onError = vi.fn();
  const dispose = createStationScene(host, () => seconds, onError);
  harness.frame();
  const [scene] = harness.render.mock.lastCall;
  const [firstCar] = scene.children.filter(object => object.isGroup && object !== platform);
  expect(firstCar.visible).toBe(false);
  seconds = 4;
  harness.frame();
  expect(firstCar.visible).toBe(true);
  expect(firstCar.position.x).toBeLessThan(-7);
  seconds = 12;
  harness.frame();
  expect(firstCar.position.x).toBeCloseTo(-7);
  expect(firstCar.position.z).toBeCloseTo(-1.8);
  seconds = 32;
  harness.frame();
  expect(firstCar.position.x).toBeGreaterThan(-7);
  expect(harness.resize).toHaveBeenCalledWith(800, 350, false);
  expect(mesh.receiveShadow).toBe(true);
  expect(onError).not.toHaveBeenCalled();

  dispose();
  expect(host.children).toHaveLength(0);
  expect(harness.frame).toBeNull();
  expect(harness.resizeObserver.disconnect).toHaveBeenCalledOnce();
  expect(releasedGeometry).toHaveBeenCalledOnce();
  expect(releasedMaterial).toHaveBeenCalledOnce();
});

test('reports missing models while mounted and ignores late callbacks', () => {
  const host = document.createElement('div');
  const onError = vi.fn();
  const dispose = createStationScene(host, () => 0, onError);
  const [, loaded, , failed] = harness.load.mock.lastCall;
  failed();
  expect(onError).toHaveBeenCalledOnce();
  dispose();
  failed();
  expect(onError).toHaveBeenCalledOnce();

  const model = new Group();
  const geometry = new BoxGeometry();
  model.add(new Mesh(geometry, new MeshStandardMaterial()));
  const released = vi.spyOn(geometry, 'dispose');
  loaded({ scene: model });
  expect(released).toHaveBeenCalledOnce();
});
