import { mkdirSync, readFileSync } from "node:fs";
import { execFileSync } from "node:child_process";
import { resolve } from "node:path";

const directory = resolve(
  process.env.WINGMAN_WEB_TEST_DIR || "/srv/build/wingman-implementation/web",
);
mkdirSync(directory, { recursive: true });
try {
  readFileSync(`${directory}/certificate.pem`);
} catch {
  execFileSync(
    "openssl",
    [
      "req",
      "-x509",
      "-newkey",
      "rsa:2048",
      "-nodes",
      "-days",
      "7",
      "-subj",
      "/CN=localhost",
      "-addext",
      "subjectAltName=DNS:localhost,IP:127.0.0.1",
      "-keyout",
      `${directory}/key.pem`,
      "-out",
      `${directory}/certificate.pem`,
    ],
    { stdio: "ignore" },
  );
}
