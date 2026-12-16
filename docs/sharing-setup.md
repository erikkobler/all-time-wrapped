# Setting up the project database (for the maintainer)

super-wrapped can upload Wrapped data of users who agree to share it. The data goes to a
Supabase project (hosted Postgres). Until the three settings below are filled in, sharing is
switched off and users are never asked.

## 1. Create the Supabase project

1. Go to <https://supabase.com>, sign in (e.g. with GitHub) and click **New project**.
2. Name: `super-wrapped`. **Region: Central EU (Frankfurt).** Set a database password and keep it
   safe – the app does not need it.
3. Wait until the project is ready.

## 2. Create the tables and functions

1. In the project, open **SQL Editor → New query**.
2. Paste the whole content of [`supabase/setup.sql`](../supabase/setup.sql) and click **Run**.
   It should report success.

This creates three tables (`participants`, `wrapped_entries`, `settings_snapshots`) that the public
key **cannot** read or change, and four functions that the app calls: register a consent, upload one
Wrapped year (replacing that year), store the weights and formulas when a playlist is created, and
withdraw (delete everything of one participant).

After an update of the app, simply run the current `setup.sql` again – existing data is kept.

## 3. Tell the app where to send data

From the project's **Connect** dialog (or *Project Settings → API Keys*) take

* the **Project URL** (`https://<something>.supabase.co`) and
* the **publishable key** (`sb_publishable_…`). Never use the *secret* key in the app.

Put them, together with the contact e-mail shown in the consent text, into
`src/all_time_wrapped/config.py` (`SHARE_URL`, `SHARE_KEY`, `SHARE_CONTACT`) and push. The
publishable key is designed to be public; it can only call the three functions above.
Everyone who installs or updates super-wrapped from then on gets the sharing request.

Check the result from your computer (writes nothing to the database):

```
all-time-wrapped check-sharing        # or: python -m all_time_wrapped.cli check-sharing
```

It should show three green ticks: functions installed, the function for weights and formulas
installed, tables closed to the public key.

## 4. Looking at the data

**Table Editor** shows `participants`, `wrapped_entries` and `settings_snapshots`; the **SQL Editor** can query and
export them as CSV. Rows are linked only by the random participant id.

## Good to know

* **Withdrawals** delete the participant and all of their rows automatically (the app calls
  `withdraw_participant`). If someone asks by e-mail for access or deletion, ask for their
  **random ID** – the app shows it under *Stored data* while they share – and look it up in
  `participants` / `wrapped_entries`.
* **Free plan:** Supabase can pause inactive free projects. While paused, uploads fail and wait on
  the users' computers; they are sent again when the app is next started after you resume the project.
* **GDPR:** you are the controller for the shared data and Supabase processes it on your behalf –
  accept Supabase's data processing agreement (DPA) in the dashboard. Keep the consent text in
  `sharing.py` in line with what you actually do (purpose, retention). This is not legal advice.
