// "Home Or Away Diagnostics": the live state of everything the integration uses.
// The card is in English whatever language Home Assistant is set to.
const T = {
  status: "Current status", changed: "Last change", why: "Why",
  held: "Home is held for", zonePending: "Change counts in", details: "Details", settings: "Settings",
  home: "Home", nearby: "Nearby", away: "Away", leaving: "Leaving?",
  door: "Door", opened: "Last opened", lock: "Lock",
  bluetooth: "Bluetooth", sender: "Phone transmitter", received: "Signal received", by: "by",
  strength: "Signal strength", needed: (n) => `${n} or better triggers Home`,
  heardFor: "Received for", silentFor: "No reception", receivers: "Bluetooth receivers",
  wifi: "Wi-Fi", connectedFor: "Connected for", disconnectedFor: "Not connected for",
  zone: "Zone", inZone: "In the zone", insideFor: "In the zone for", outsideFor: "Outside the zone for",
  noPosition: "unknown: the phone has no position", unused: "not set up",
  leave: "Detection of leaving home", doorOpened: "Door has been opened", countdown: "Countdown after door open",
  silentDoor: "Signal lost during countdown", silent: "Signal lost",
  triggers: (n, to) => `${n} s triggers ${to}`,
  further: "Detection of going away",
  onDrop: (n) => `disconnect + ${n} s lost triggers Nearby`,
  onOutside: (n) => `No + no Wi-Fi + ${n} s lost triggers Away`,
  noZone: "Signal lost, position unknown",
  noZoneAfter: (t) => `${t} and no Wi-Fi triggers Away`,
  back: "Detection of returning home", wifiConnected: "Wi-Fi connected", btReceived: "Bluetooth received",
  armed: "Will unlock on return", lastReturn: "Last return", dry: "Dry run: the door is not unlocked",
  yes: "Yes", no: "No", never: "never", unknown: "unknown", connected: "Connected", disconnected: "Not connected",
  open: "Open", closed: "Closed", locked: "Locked", unlocked: "Unlocked",
  test: "Phone check test", pause: "Pause between calls (s)", start: "Start", stop: "Stop",
  testNote: (n) => `Asks the phone to send its sensors, at most ${n} times. It changes no rules.`,
  noNotify: "Choose a notify service in the settings to use this.",
  call: "Call", noAnswer: "nothing received", waiting: "waiting…", unchanged: "unchanged",
  and: "and", units: { day: ["day", "days"], hour: ["hour", "hours"], minute: ["minute", "minutes"], second: ["s", "s"] },
  missing: "Home Or Away is not set up.", notSetUp: "not set up", openIt: "Open Home Or Away",
  howTo: (name) => `${name} has no setup yet. An administrator creates it: open Home Or Away below, press "Add person" and choose ${name}.`,
};

// The phone check test is hidden for now; set to true to bring it back.
const PHONE_CHECK = false;

const COLORS = { home: "var(--success-color, #43a047)", nearby: "var(--warning-color, #ffa600)", away: "var(--secondary-text-color, #727272)" };

const STYLE = `<style>
  .hoa select { width:100%; box-sizing:border-box; padding:8px; font:inherit; border-radius:8px;
    border:1px solid var(--divider-color); color:var(--primary-text-color); background:var(--card-background-color); }
  .hoa section { margin-top:12px; padding:10px 12px; border:1px solid var(--divider-color); border-radius:10px; }
  .hoa header { display:flex; justify-content:space-between; align-items:center; margin-bottom:4px; }
  .hoa h3 { margin:0; font-size:1em; font-weight:600; }
  .hoa button { background:none; border:0; padding:2px 0 2px 12px; font:inherit; font-size:.9em; cursor:pointer; color:var(--primary-color); }
  .hoa .row { display:flex; justify-content:space-between; gap:12px; padding:2px 0; }
  .hoa .row > span:first-child, .hoa small { color:var(--secondary-text-color); }
  .hoa .row > span:last-child { text-align:right; }
  .hoa .big { font-size:1.8em; font-weight:600; }
  .hoa .dry { margin-top:12px; color:var(--warning-color, #ffa600); }
  .hoa .foot { margin-top:12px; text-align:right; }
  .hoa a { color:var(--primary-color); }
  .hoa input { width:5em; font:inherit; padding:4px; color:var(--primary-text-color);
    background:var(--card-background-color); border:1px solid var(--divider-color); border-radius:6px; }
  .hoa .call { margin-top:8px; font-weight:600; }
</style>`;

const escape = (value) =>
  String(value).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const row = (label, value, note) =>
  `<div class="row"><span>${escape(label)}</span><span>${escape(value)}${note ? ` <small>(${escape(note)})</small>` : ""}</span></div>`;
const button = (entity, text) =>
  entity ? `<button data-entity="${escape(entity)}">${escape(text)}</button>` : "";
const secondsSince = (time) => Math.max(0, Math.floor((Date.now() - Date.parse(time)) / 1000));

// "7 hours and 3 minutes": the two largest units are enough.
const duration = (t, seconds) => {
  const parts = [];
  let rest = seconds;
  for (const [unit, size] of [["day", 86400], ["hour", 3600], ["minute", 60], ["second", 1]]) {
    const count = Math.floor(rest / size);
    rest -= count * size;
    if (unit === "second" && seconds >= 3600) continue;
    if (count || (unit === "second" && !parts.length)) parts.push(`${count} ${t.units[unit][count === 1 ? 0 : 1]}`);
  }
  return parts.slice(0, 2).join(` ${t.and} `);
};

class HomeOrAwayDiagnostics extends HTMLElement {
  static getStubConfig() {
    return {};
  }

  setConfig(config) {
    this._config = config;
  }

  getCardSize() {
    return 12;
  }

  set hass(hass) {
    this._hass = hass;
    this._update();
  }

  // Seconds tick between the sensor's updates.
  connectedCallback() {
    this._timer = setInterval(() => this._hass && this._update(), 1000);
  }

  disconnectedCallback() {
    clearInterval(this._timer);
  }

  _build() {
    this.innerHTML = `${STYLE}<ha-card header="Home Or Away"><div class="card-content hoa">
      <select></select><main></main>
      <section class="test"><header><h3></h3><button></button></header>
        <div class="row"><span></span><input type="number" min="10" max="600" value="30"></div>
        <small></small><div></div></section></div></ha-card>`;
    this._test = this.querySelector("section.test");
    this._testTitle = this.querySelector("section.test h3");
    this._testButton = this.querySelector("section.test button");
    this._testPause = this.querySelector("section.test span");
    this._testInput = this.querySelector("section.test input");
    this._testNote = this.querySelector("section.test small");
    this._testLog = this.querySelector("section.test small + div");
    this._testButton.addEventListener("click", () => {
      const running = this._checked?.attributes.phone_check.running;
      this._hass.callService("home_or_away", "phone_check", {
        entity_id: this._checked.entity_id,
        start: !running,
        interval: Number(this._testInput.value) || 30,
      });
    });
    this._list = this.querySelector("select");
    this._main = this.querySelector("main");
    this._list.addEventListener("change", () => {
      this._selected = this._list.value;
      this._update();
    });
    // Opens Home Assistant's own dialog, which has the history.
    this._main.addEventListener("click", (event) => {
      const entityId = event.target.dataset?.entity;
      if (!entityId) return;
      this.dispatchEvent(new CustomEvent("hass-more-info", { bubbles: true, composed: true, detail: { entityId } }));
    });
  }

  // Only what changed is redrawn, so that a button is not replaced under your finger.
  _draw(parts) {
    const box = (part) => (part.title
      ? `<section><header><h3>${escape(part.title)}</h3>${part.action || ""}</header><div></div></section>`
      : "<div></div>");
    const frame = parts.map(box).join("");
    if (frame !== this._frame) {
      this._main.innerHTML = this._frame = frame;
      this._bodies = [];
    }
    const nodes = this._main.children;
    parts.forEach((part, i) => {
      if (this._bodies[i] === part.body) return;
      this._bodies[i] = part.body;
      (part.title ? nodes[i].lastElementChild : nodes[i]).innerHTML = part.body;
    });
  }

  _update() {
    const hass = this._hass;
    const t = T;
    if (!this._list) this._build();
    const people = Object.values(hass.states).filter(
      (s) => s.attributes.unlock_on_return !== undefined);
    // Users without a setup are known from the Person linked to them.
    const set = new Set(people.map((s) => s.attributes.user_id));
    const unset = Object.values(hass.states)
      .filter((s) => s.entity_id.startsWith("person.") && s.attributes.user_id && !set.has(s.attributes.user_id))
      .map((s) => ({ id: s.attributes.user_id, name: s.attributes.friendly_name }));
    if (hass.user && !set.has(hass.user.id) && !unset.some((u) => u.id === hass.user.id)) {
      unset.push({ id: hass.user.id, name: hass.user.name });
    }
    const entries = [
      ...people.map((s) => ({ key: s.entity_id, name: s.attributes.person, user: s.attributes.user_id, state: s })),
      ...unset.map((u) => ({ key: `user:${u.id}`, name: u.name, user: u.id })),
    ];
    // Chosen in the list, else set in the card's YAML, else yourself.
    const shown =
      entries.find((e) => e.key === this._selected) ||
      entries.find((e) => e.key === this._config.entity) ||
      entries.find((e) => e.user === hass.user?.id) ||
      entries[0];
    // Rebuilding an open list would close it.
    const options = entries
      .map((e) => `<option value="${escape(e.key)}">${escape(e.name)}${e.state ? "" : ` (${t.notSetUp})`}</option>`)
      .join("");
    if (options !== this._options) this._list.innerHTML = this._options = options;
    this._list.style.display = entries.length ? "" : "none";
    if (shown) this._list.value = shown.key;
    const link = (text) =>
      `<div class="foot"><a href="/config/integrations/integration/home_or_away">${escape(text)}</a></div>`;
    this._updateTest(t, shown?.state);
    if (shown?.state) {
      this._draw([...this._sections(hass, t, shown.state), { body: link(`${t.settings} ⚙`) }]);
    } else {
      this._draw([{ body: shown ? `<p>${escape(t.howTo(shown.name))}</p>${link(t.openIt)}` : escape(t.missing) }]);
    }
  }

  // Kept apart from the other sections, so that typing is not interrupted.
  _updateTest(t, state) {
    const check = PHONE_CHECK ? state?.attributes.phone_check : undefined;
    this._test.style.display = check ? "" : "none";
    this._checked = check ? state : null;
    if (!check) return;
    this._testTitle.textContent = t.test;
    this._testPause.textContent = t.pause;
    this._testButton.textContent = check.running ? t.stop : t.start;
    this._testButton.style.display = check.available ? "" : "none";
    this._testNote.textContent = check.available ? t.testNote(check.max_calls) : t.noNotify;
    const clock = (time) => new Date(time).toLocaleTimeString("en-GB");
    const log = check.calls
      .map((call, i) => {
        const after = (update) => `+${Math.round((Date.parse(update.at) - Date.parse(call.sent)) / 1000)} s`;
        const last = i === check.calls.length - 1;
        const rows = call.updates
          .map((u) => row(`${after(u)} ${u.name}`, u.value, u.changed ? "" : t.unchanged))
          .join("");
        return `<div class="call">${escape(`${t.call} ${i + 1}, ${clock(call.sent)}`)}</div>`
          + (call.error ? `<div class="dry">${escape(call.error)}</div>` : "")
          + (rows || `<small>${escape(last && check.running ? t.waiting : t.noAnswer)}</small>`);
      })
      .reverse()
      .join("");
    if (log !== this._log) this._testLog.innerHTML = this._log = log;
  }

  _sections(hass, t, state) {
    const a = state.attributes;
    const presence = state.state;
    const word = (value) => t[value] || value;
    const yesNo = (value) => (value ? t.yes : t.no);
    const ago = (time) => {
      if (!time) return t.never;
      const seconds = secondsSince(time);
      const [size, unit] =
        seconds < 60 ? [1, "second"] : seconds < 3600 ? [60, "minute"]
        : seconds < 86400 ? [3600, "hour"] : [86400, "day"];
      return new Intl.RelativeTimeFormat("en").format(-Math.floor(seconds / size), unit);
    };
    const silent = !a.ble_heard && a.ble_silent_since ? secondsSince(a.ble_silent_since) : 0;
    const zone = a.zone_problem === "not_configured" ? t.unused
      : a.zone_problem ? t.noPosition : yesNo(a.inside_zone);
    const wifi = a.wifi_connected == null ? t.unused
      : a.wifi_connected ? t.connected : t.disconnected;
    const sender = hass.states[a.transmitter_entity];
    const sending = sender?.state === "Transmitting";
    const power = [sender?.attributes["Advertise mode"], sender?.attributes["Transmitting power"]].filter(Boolean).join(", ");
    const until = (time) => Math.max(0, Math.ceil((Date.parse(time) - Date.now()) / 1000));
    const label = a.detail === "leaving" ? t.leaving : word(presence);

    const sections = [
      {
        title: t.status, action: button(state.entity_id, t.details),
        body: `<div class="big" style="color:${COLORS[presence] || "inherit"}">${escape(label)}</div>`
          + row(t.changed, ago(a.since))
          + (a.reason ? row(t.why, a.reason) : "")
          + (a.home_held_until && until(a.home_held_until) ? row(t.held, `${until(a.home_held_until)} s`) : "")
          + (a.dry_run ? `<div class="dry">${escape(t.dry)}</div>` : ""),
      },
      {
        title: t.door, action: button(a.doors[0]?.entity_id, t.details),
        body: a.doors.map((door) => row(door.name, word(door.state))).join("")
          + row(t.opened, a.last_door_opened ? ago(a.last_door_opened) : t.unknown)
          + (a.lock_entity ? row(t.lock, word(a.lock_state)) : ""),
      },
      {
        title: t.bluetooth, action: button(a.transmitter_entity, t.details),
        body: row(t.sender, sender ? (sending ? t.yes : `${t.no} (${sender.state})`) : "-", sending && power)
          + row(t.received, yesNo(a.ble_heard), a.ble_heard && a.ble_receiver && `${t.by} ${a.ble_receiver}`)
          + (a.ble_heard
            ? row(t.strength, `${a.ble_signal} dBm`, t.needed(a.ble_min_signal))
              + (a.ble_heard_since ? row(t.heardFor, duration(t, secondsSince(a.ble_heard_since))) : "")
            : row(t.silentFor, duration(t, silent), t.triggers(a.silence_seconds, t.nearby)))
          + row(t.receivers, a.bluetooth_receivers),
      },
      {
        title: t.wifi, action: button(a.wifi_entity, t.details),
        body: row(t.wifi, wifi, a.wifi_connected != null && a.wifi_value && word(a.wifi_value))
          + (a.wifi_connected != null
            ? row(a.wifi_connected ? t.connectedFor : t.disconnectedFor,
              a.wifi_since ? duration(t, secondsSince(a.wifi_since)) : t.unknown) : ""),
      },
      {
        title: t.zone, action: button(a.zone_problem === "not_configured" ? null : a.tracker_entity, t.details),
        body: row(t.inZone, zone)
          + (a.zone_counts_at && until(a.zone_counts_at) ? row(t.zonePending, `${until(a.zone_counts_at)} s`) : "")
          + (!a.zone_problem
            ? row(a.inside_zone ? t.insideFor : t.outsideFor,
              a.zone_since ? duration(t, secondsSince(a.zone_since)) : t.unknown) : ""),
      },
    ];

    // What can still move you towards Away.
    const outside = () => (a.zone_problem === "not_configured" ? ""
      : row(t.inZone, zone, t.onOutside(a.wifi_silence_seconds)));
    // The long timeout only counts when the zone cannot answer.
    const noZone = () => (a.zone_problem
      ? row(t.noZone, duration(t, silent), t.noZoneAfter(duration(t, a.away_after_seconds))) : "");

    if (presence === "home") {
      const left = a.leaving_until ? Math.ceil((Date.parse(a.leaving_until) - Date.now()) / 1000) : 0;
      sections.push({
        title: t.leave,
        body: row(t.doorOpened, yesNo(left > 0))
          + (left > 0
            ? row(t.countdown, `${left} s`)
              + row(t.silentDoor, `${silent} s`, t.triggers(a.door_silence_seconds, t.nearby))
            : "")
          + row(t.silent, duration(t, silent), t.triggers(a.silence_seconds, t.nearby))
          + (a.wifi_connected == null ? ""
            : row(t.wifiConnected, yesNo(a.wifi_connected), t.onDrop(a.wifi_silence_seconds)))
          + outside() + noZone(),
      });
    } else {
      if (presence === "nearby") {
        sections.push({
          title: t.further,
          body: row(t.silent, duration(t, silent))
            + (a.wifi_connected == null ? "" : row(t.wifiConnected, yesNo(a.wifi_connected)))
            + outside() + noZone(),
        });
      }
      sections.push({
        title: t.back,
        body: row(t.inZone, zone, `${t.yes} → ${t.nearby}`)
          + row(t.wifiConnected, a.wifi_connected == null ? t.unused : yesNo(a.wifi_connected), `${t.yes} → ${t.nearby}`)
          + row(t.btReceived, yesNo(a.ble_heard), `${t.yes} → ${t.home}`)
          + row(t.armed, yesNo(a.unlock_on_return))
          + row(t.lastReturn, ago(a.last_unlock)),
      });
    }
    return sections;
  }
}

customElements.define("home-or-away-diagnostics", HomeOrAwayDiagnostics);
window.customCards = window.customCards || [];
window.customCards.push({
  type: "home-or-away-diagnostics",
  name: "Home Or Away Diagnostics",
  description: "Live state of doors, lock, phone signal and more.",
});
