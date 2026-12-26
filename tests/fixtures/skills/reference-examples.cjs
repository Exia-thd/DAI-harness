/* Actual distributed snippets run at their external API boundaries. No browser,
 * game engine or MCP transport is exercised by this probe. */
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const ts = require("typescript");

const root = process.argv[3] || path.resolve(__dirname, "../../..");
const read = (relative) => fs
    .readFileSync(path.join(root, relative), "utf8")
    .replace(/\r\n/g, "\n");
const compile = (source) =>
  ts.transpileModule(source, {
    compilerOptions: {
      target: ts.ScriptTarget.ES2022,
      module: ts.ModuleKind.CommonJS,
    },
  }).outputText;

function projectiles() {
  const blocks = [
    ...read("skills/game-engineer/LITE.md").matchAll(
      /```typescript\n([\s\S]*?)```/g,
    ),
  ];
  const source = blocks.find((match) =>
    match[1].includes("export class ProjectileManager"),
  )?.[1];
  assert.ok(source, "ProjectileManager example exists");
  const exported = {};
  vm.runInNewContext(
    compile(source),
    {
      exports: exported,
      require: () => ({
        default: { Physics: { Arcade: { Image: class {} } } },
      }),
    },
    { timeout: 1000 },
  );
  const make = () => {
    const bullet = {
      active: false,
      visible: false,
      y: 0,
      body: {
        enable: true,
        velocity: { y: 0 },
        setVelocityY(v) {
          this.velocity.y = v;
        },
      },
      setActive(v) {
        this.active = v;
        return this;
      },
      setVisible(v) {
        this.visible = v;
        return this;
      },
      setVelocityY(v) {
        this.body.setVelocityY(v);
        return this;
      },
      enableBody(reset, x, y, active, visible) {
        if (reset) this.y = y;
        this.body.enable = true;
        this.active = active;
        this.visible = visible;
        return this;
      },
      disableBody(disable, hide) {
        this.body.enable = false;
        if (disable) this.active = false;
        if (hide) this.visible = false;
        return this;
      },
    };
    const group = {
      get(x, y) {
        if (bullet.active) return null;
        bullet.y = y;
        return bullet;
      },
      getChildren() {
        return [bullet];
      },
      killAndHide(target) {
        target.active = false;
        target.visible = false;
      },
    };
    const scene = { physics: { add: { group: () => group } } };
    return { bullet, manager: new exported.ProjectileManager(scene) };
  };
  const distances = [30, 60, 120].map((fps) => {
    const { bullet, manager } = make();
    manager.fireBullet(10, 1000, 600, 1 / fps);
    const initialY = bullet.y;
    // Arcade Body velocity is pixels/second; integrate for exactly one second.
    for (let frame = 0; frame < fps; frame++)
      bullet.y += bullet.body.velocity.y / fps;
    return initialY - bullet.y;
  });
  const { bullet, manager } = make();
  manager.fireBullet(10, 10, 600, 1 / 60);
  bullet.y = -1;
  manager.update();
  const inactiveBodyEnabled = bullet.body.enable;
  manager.fireBullet(20, 1000, 600, 1 / 60);
  const reuse = {
    active: bullet.active,
    visible: bullet.visible,
    enabled: bullet.body.enable,
  };
  return { distances, inactiveBodyEnabled, reuse };
}

const probes = { projectiles };
Promise.resolve()
  .then(() => {
    assert.ok(probes[process.argv[2]], "known probe");
    return probes[process.argv[2]]();
  })
  .then((result) => process.stdout.write(JSON.stringify(result) + "\n"))
  .catch((error) => {
    console.error(error);
    process.exitCode = 1;
  });
