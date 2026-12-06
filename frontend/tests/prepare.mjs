import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { execFileSync } from "node:child_process";
import { resolve } from "node:path";

const directory = resolve(
  process.env.WINGMAN_WEB_TEST_DIR || "/srv/build/wingman-implementation/web",
);
mkdirSync(directory, { recursive: true });
const openssl = (...args) =>
  execFileSync("openssl", args, { stdio: "ignore" });
try {
  readFileSync(`${directory}/ca.pem`);
  openssl("x509", "-in", `${directory}/certificate.pem`, "-checkend", "3600", "-noout");
  openssl("verify", "-x509_strict", "-CAfile", `${directory}/ca.pem`, `${directory}/certificate.pem`);
} catch {
  openssl(
    "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "7",
    "-subj", "/CN=Wingman acceptance CA",
    "-addext", "basicConstraints=critical,CA:TRUE",
    "-addext", "keyUsage=critical,keyCertSign,cRLSign",
    "-keyout", `${directory}/ca-key.pem`, "-out", `${directory}/ca.pem`,
  );
  openssl(
    "req", "-new", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=localhost",
    "-keyout", `${directory}/key.pem`, "-out", `${directory}/server.csr`,
  );
  writeFileSync(`${directory}/server.ext`, [
    "basicConstraints=critical,CA:FALSE",
    "keyUsage=critical,digitalSignature,keyEncipherment",
    "extendedKeyUsage=serverAuth",
    "subjectKeyIdentifier=hash",
    "authorityKeyIdentifier=keyid,issuer",
    "subjectAltName=DNS:localhost,IP:127.0.0.1",
    "",
  ].join("\n"));
  openssl(
    "x509", "-req", "-in", `${directory}/server.csr`,
    "-CA", `${directory}/ca.pem`, "-CAkey", `${directory}/ca-key.pem`,
    "-CAcreateserial", "-days", "7", "-extfile", `${directory}/server.ext`,
    "-out", `${directory}/server.pem`,
  );
  // A real leaf and CA chain works with both browser and Rust TLS validation.
  writeFileSync(`${directory}/certificate.pem`,
    readFileSync(`${directory}/server.pem`, "utf8") +
    readFileSync(`${directory}/ca.pem`, "utf8"));
}
