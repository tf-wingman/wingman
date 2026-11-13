import { cp, mkdir, readFile, readdir, access } from 'node:fs/promises';
import { resolve, dirname, extname, join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { execFileSync } from 'node:child_process';

export const root = dirname(fileURLToPath(import.meta.url));
export async function check(source = join(root, 'src')) {
  const html = await readFile(join(source, 'index.html'), 'utf8');
  const references = [...html.matchAll(/(?:src|href)=["']([^"']+)["']/g)].map(match => match[1]);
  for (const ref of references) {
    if (!ref.startsWith('/static/')) continue;
    await access(join(source, ref.slice('/static/'.length)));
  }
  for (const name of await readdir(source, { recursive: true })) {
    if (extname(name) === '.js') execFileSync(process.execPath, ['--check', join(source, name)], { stdio: 'pipe' });
  }
}
export async function build(output = join(root, 'dist')) {
  await check();
  await mkdir(output, { recursive: true });
  await cp(join(root, 'src'), output, { recursive: true });
  return output;
}
if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) {
  const [command, ...args] = process.argv.slice(2);
  if (command === 'check' && args.length === 0) await check();
  else if (command === 'build' && (args.length === 0 || (args.length === 2 && args[0] === '--out-dir'))) {
    console.log(await build(args.length ? resolve(args[1]) : undefined));
  } else throw new Error('Usage: node tools.mjs check | build [--out-dir PATH]');
}
