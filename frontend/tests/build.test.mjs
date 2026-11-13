import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, readFile, rm, cp, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { build, check, root } from '../tools.mjs';

test('deployable frontend builds to a chosen location and resolves HTML assets', async () => {
  const temporary = await mkdtemp(join(tmpdir(), 'frontend-'));
  try {
    const output = join(temporary, 'chosen', 'public');
    await build(output);
    await check(output);
    assert.equal(await readFile(join(output, 'index.html'), 'utf8'), await readFile(join(root, 'src/index.html'), 'utf8'));
    const broken = join(temporary, 'broken');
    await cp(output, broken, { recursive: true });
    await writeFile(join(broken, 'index.html'), '<script src="/static/missing.js"></script>');
    await assert.rejects(check(broken), { code: 'ENOENT' });
  } finally { await rm(temporary, { recursive: true, force: true }); }
});
