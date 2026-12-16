# Security and private data

Use this application on a trusted single-user machine. The dashboard listens on loopback. Set CAREER_AGENT_UI_PASSWORD in the launch environment to require a password per browser session. Without it, local access is open. The session lock does not protect an already downloaded file or other signed-in browser sessions. Do not publish it through a tunnel or shared server. Keep the browser origin and XSRF checks enabled. Shut down the process after use.

Use only documents you trust. A size limit cannot eliminate resource exhaustion or parser vulnerabilities. Do not paste secrets. Treat listings, provider responses and manual AI replies as untrusted. Only confirmed drafts can change profile facts. Manual mode places the decision to share in your hands. Connected analysis sends the displayed prompt directly to your chosen provider. Redaction cannot reliably identify names, employers or sensitive business data.

Dashboard exports are encrypted with a fresh salt and nonce using scrypt and AES-256-GCM. Choose a unique high-entropy passphrase and keep it in a password manager. To recover an export, run the following inside the UI environment.

    python -m career_agent.backup profile.career-backup /private/location/recovered.json

The command prompts for the passphrase and writes plaintext to a new file outside Git. Never execute SQL from untrusted exports.

SQLite, CLI reports, local migration backups and the initial configuration are unencrypted by the app. For encryption at rest set CAREER_AGENT_HOME to a private directory on a mounted encrypted volume before initializing a profile. A new location does not automatically move existing files. Use OS disk encryption, restrict filesystem permissions and unmount the volume after stopping the app. Keep them outside Git and restrict OS access. File permissions depend on your OS. Removing one entry does not purge earlier revisions. Data controls can remove the entire profile, generated daily reports, migration backups and application caches. Close other sessions and remove downloads, clipboard copies and external backups separately. This operation does not securely overwrite physical storage.

Use environment variables in the launching process for optional credentials. Never put them in arguments, screenshots, tracked files, sample payloads or tickets. Revoke suspected leaked credentials immediately. Report suspected vulnerabilities through a private maintainer channel or GitHub private vulnerability reporting when enabled. Do not attach real user data or credentials.

See [publication checks](docs/privacy.md) and [contribution workflow](CONTRIBUTING.md).
