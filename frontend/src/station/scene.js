import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { bays, stationVisits } from './visits.js';
import modelUrl from './station.glb?url';

export const palette = ['#62efd3', '#ffbd75', '#9caaff'];

function car(color) {
  const group = new THREE.Group();
  const paint = new THREE.MeshStandardMaterial({ color, metalness: 0.18, roughness: 0.37 });
  const black = new THREE.MeshStandardMaterial({ color: '#101620', roughness: 0.88 });
  const glass = new THREE.MeshStandardMaterial({ color: '#19324a', metalness: 0.3, roughness: 0.2 });
  const headlight = new THREE.MeshBasicMaterial({ color: '#eafffa' });
  const taillight = new THREE.MeshBasicMaterial({ color: '#fa584b' });
  function part(geometry, material, x, y, z) {
    const mesh = new THREE.Mesh(geometry, material);
    mesh.position.set(x, y, z);
    mesh.castShadow = true;
    group.add(mesh);
    return mesh;
  }

  part(new THREE.BoxGeometry(1.46, 0.46, 2.76), paint, 0, 0.51, 0);
  part(new THREE.BoxGeometry(1.24, 0.36, 1.38), glass, 0, 0.86, -0.08);
  part(new THREE.BoxGeometry(1.22, 0.065, 0.85), paint, 0, 1.073, -0.16);
  for (const side of [-1, 1]) {
    part(new THREE.BoxGeometry(0.34, 0.11, 0.04), headlight, side * 0.44, 0.59, 1.39);
    part(new THREE.BoxGeometry(0.34, 0.11, 0.04), taillight, side * 0.44, 0.58, -1.39);
    for (const wheel of [-1, 1]) {
      part(new THREE.CylinderGeometry(0.27, 0.27, 0.19, 12), black, side * 0.73, 0.27, wheel * 0.88)
        .rotation.z = Math.PI / 2;
    }
  }
  return group;
}

function roadPath(x, leaving) {
  const points = leaving
    ? [[x, -1.8], [x, -3.3], [x + 2.8, -3.4], [x + 3.2, 2.1], [x + 5.5, 5.2], [20.5, 5.2]]
    : [[-20.5, 7.7], [x - 3.1, 7.7], [x, 2.1], [x, -1.8]];
  return new THREE.CatmullRomCurve3(points.map(([px, pz]) => new THREE.Vector3(px, 0, pz)));
}

function disposeScene(scene) {
  const geometries = new Set();
  const materials = new Set();
  scene.traverse(object => {
    if (object.geometry) geometries.add(object.geometry);
    for (const material of [object.material].flat().filter(Boolean)) materials.add(material);
  });
  geometries.forEach(geometry => geometry.dispose());
  materials.forEach(material => material.dispose());
}

export function createStationScene(host, clock, onError, liveVisits) {
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFShadowMap;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  host.appendChild(renderer.domElement);
  const scene = new THREE.Scene();
  const camera = new THREE.OrthographicCamera();
  camera.position.set(22, 32, 31);
  camera.lookAt(0, 0, 0);
  scene.add(new THREE.HemisphereLight('#edf8ff', '#394651', 2.25));
  const sun = new THREE.DirectionalLight('#fff0d5', 2.7);
  sun.position.set(-12, 22, -6);
  sun.castShadow = true;
  Object.assign(sun.shadow.camera, { left: -29, right: 29, top: 22, bottom: -22 });
  sun.shadow.mapSize.set(1024, 1024);
  sun.shadow.normalBias = 0.035;
  scene.add(sun);

  const vehicles = bays.map((x, index) => {
    const mesh = car(palette[index]);
    mesh.visible = false;
    scene.add(mesh);
    return { mesh, arriving: roadPath(x, false), departing: roadPath(x, true) };
  });

  let disposed = false;
  const wheelPosition = new THREE.Vector3();
  const heading = new THREE.Vector3();
  const resize = () => {
    const { clientWidth: width, clientHeight: height } = host;
    const aspect = Math.max(1, width) / Math.max(1, height);
    const halfHeight = Math.max(14, 24 / aspect);
    Object.assign(camera, { left: -halfHeight * aspect, right: halfHeight * aspect, top: halfHeight, bottom: -halfHeight });
    camera.updateProjectionMatrix();
    renderer.setSize(width, height, false);
  };

  const resizeObserver = new ResizeObserver(resize);
  resizeObserver.observe(host);
  resize();

  new GLTFLoader().load(modelUrl, ({ scene: model }) => {
    if (disposed) {
      disposeScene(model);
      return;
    }
    model.traverse(object => {
      if (object.isMesh) {
        object.castShadow = true;
        object.receiveShadow = true;
      }
    });
    scene.add(model);
  }, undefined, () => { if (!disposed) onError('Blender modeli yüklenemedi.'); });

  renderer.setAnimationLoop(() => {
    for (const vehicle of vehicles) vehicle.mesh.visible = false;
    for (const visit of liveVisits?.() ?? stationVisits(clock())) {
      const { mesh, arriving, departing } = vehicles[visit.bay];
      mesh.visible = visit.stage !== 'waiting';
      if (!mesh.visible) continue;
      const path = visit.stage === 'departing' ? departing : arriving;
      const progress = visit.stage === 'charging' ? 1 : visit.progress;
      path.getPointAt(progress, wheelPosition);
      path.getTangentAt(progress, heading);
      mesh.position.copy(wheelPosition);
      mesh.rotation.y = Math.atan2(heading.x, heading.z);
    }
    renderer.render(scene, camera);
  });

  return () => {
    disposed = true;
    renderer.setAnimationLoop(null);
    resizeObserver.disconnect();
    disposeScene(scene);
    renderer.dispose();
    renderer.domElement.remove();
  };
}
