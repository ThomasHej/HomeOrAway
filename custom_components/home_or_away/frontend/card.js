// "Home Or Away Diagnostics": the live state of everything the integration uses.
const TEXT = {
  en: {
    door: "Door", lock: "Lock", heard: "Phone heard", signal: "Signal (needed for home)", armed: "Will unlock on return", settings: "Settings",
    silent: "Silent for (gone after)", receiver: "Heard by", receivers: "Bluetooth receivers",
    transmitter: "Phone transmitter", wifi: "Wi-Fi", zone: "In zone",
    leaving: "Leaving time left", lastDoor: "Door last opened", lastReturn: "Last return",
    yes: "yes", no: "no", unused: "not used", never: "never", dry: "dry run",
    connected: "connected", disconnected: "not connected", open: "open", closed: "closed",
    missing: "Home Or Away is not set up.",
    presence: "Presence", detail: "Detailed state", noPosition: "unknown: the phone tracker has no position",
    home: "Home", nearby: "Nearby", away: "Away", leaving_: "Leaving?", away_nearby: "Away, nearby",
    results: {},
  },
  da: {
    door: "Dør", lock: "Lås", heard: "Telefon høres", signal: "Signal (krav for hjemme)", armed: "Låser op ved hjemkomst", settings: "Indstillinger",
    silent: "Stille i (væk efter)", receiver: "Høres af", receivers: "Bluetooth-modtagere",
    transmitter: "Telefonens sender", wifi: "Wi-Fi", zone: "I zonen",
    leaving: "Tid tilbage til at gå", lastDoor: "Dør sidst åbnet", lastReturn: "Sidst kommet hjem",
    yes: "ja", no: "nej", unused: "bruges ikke", never: "aldrig", dry: "testtilstand",
    connected: "forbundet", disconnected: "ikke forbundet", open: "åben", closed: "lukket",
    locked: "låst", unlocked: "ulåst",
    missing: "Home Or Away er ikke sat op.",
    presence: "Tilstedeværelse", detail: "Detaljeret status", noPosition: "ukendt: telefonens tracker har ingen position",
    home: "Hjemme", nearby: "I nærheden", away: "Ude", leaving_: "På vej ud?", away_nearby: "Ude, i nærheden",
    results: {
      "leaving timer started": "nedtælling startet",
      "ignored, phone not heard": "ignoreret, telefonen høres ikke",
      "ignored, already away": "ignoreret, allerede ude",
    },
  },
};

const escape = (value) =>
  String(value).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);

class HomeOrAwayDiagnostics extends HTMLElement {
  static getStubConfig() {
    return {};
  }

  setConfig(config) {
    this._config = config;
  }

  getCardSize() {
    return 8;
  }

  set hass(hass) {
    this._hass = hass;
    this._update();
  }

  _update() {
    const hass = this._hass;
    const t = TEXT[hass.language] || TEXT.en;
    const people = Object.values(hass.states).filter(
      (s) => s.attributes.unlock_on_return !== undefined);
    // Chosen in the list, else set in the card's YAML, else yourself.
    const shown =
      people.find((s) => s.entity_id === this._selected) ||
      people.find((s) => s.entity_id === this._config.entity) ||
      people.find((s) => s.attributes.user_id === hass.user?.id) ||
      people[0];
    if (!this._body) {
      this.innerHTML = `<ha-card header="Home Or Away"><div class="card-content">
        <select style="width:100%;margin-bottom:12px;padding:6px;font:inherit;color:var(--primary-text-color);background:var(--card-background-color)"></select>
        <div></div></div></ha-card>`;
      this._list = this.querySelector("select");
      this._body = this.querySelector("select + div");
      this._list.addEventListener("change", () => {
        this._selected = this._list.value;
        this._update();
      });
    }
    // Only redraw what changed: rebuilding an open list would close it.
    const options = people
      .map((s) => `<option value="${escape(s.entity_id)}">${escape(s.attributes.person)}</option>`)
      .join("");
    if (options !== this._options) this._list.innerHTML = this._options = options;
    this._list.style.display = people.length ? "" : "none";
    if (shown) this._list.value = shown.entity_id;
    const body = shown?.attributes.doors
      ? `${this._person(hass, t, shown)}
        <div style="margin-top:12px;text-align:right"><a href="/config/integrations/integration/home_or_away" style="color:var(--primary-color)">${t.settings} ⚙</a></div>`
      : t.missing;
    if (body !== this._html) this._body.innerHTML = this._html = body;
  }

  _person(hass, t, state) {
    const a = state.attributes;
    const or = (value, fallback = "-") => value ?? fallback;
    const word = (value) => t[value] || value;
    const flag = (value, yes, no) => (value == null ? t.unused : value ? yes : no);
    const ago = (time) => {
      if (!time) return t.never;
      const seconds = Math.max(0, (Date.now() - Date.parse(time)) / 1000);
      const [size, unit] =
        seconds < 60 ? [1, "second"] : seconds < 3600 ? [60, "minute"]
        : seconds < 86400 ? [3600, "hour"] : [86400, "day"];
      return new Intl.RelativeTimeFormat(hass.language).format(-Math.floor(seconds / size), unit);
    };
    const result = a.last_door_result;
    const rows = [
      ...Object.entries(a.doors).map(([name, value]) => [`${t.door}: ${name}`, word(value)]),
      [t.lock, a.lock_state == null ? t.unused : word(a.lock_state)],
      [t.heard, a.ble_heard ? t.yes : t.no],
      [t.signal, `${or(a.ble_signal)} dBm (${a.ble_min_signal})`],
      [t.silent, `${or(a.ble_silent_seconds)} s (${a.ble_timeout_seconds})`],
      [t.receiver, or(a.ble_receiver)],
      [t.receivers, a.bluetooth_receivers],
      [t.transmitter, or(a.phone_transmitter)],
      [t.wifi, a.wifi_connected == null ? t.unused
        : `${a.wifi_connected ? t.connected : t.disconnected} (${or(a.wifi_value)})`],
      [t.zone, a.zone_problem === "no_position" ? t.noPosition : flag(a.inside_zone, t.yes, t.no)],
      [t.leaving, `${or(a.leaving_seconds_left)} s`],
      [t.lastDoor, result ? `${ago(a.last_door_opened)}: ${t.results[result] || result}` : t.never],
      [t.lastReturn, ago(a.last_unlock)],
      [t.armed, a.unlock_on_return ? t.yes : t.no],
    ];
    const presence = a.presence;
    const detail = state.state === "leaving" ? t.leaving_ : t[state.state] || state.state;
    const top = [[t.presence, t[presence] || presence || "-"], [t.detail, detail]]
      .map(([name, value]) =>
        `<div style="flex:1"><div style="color:var(--secondary-text-color)">${escape(name)}</div><div style="font-size:1.6em">${escape(value)}</div></div>`)
      .join("");
    const body = rows
      .map(([name, value]) =>
        `<tr><td style="padding:3px 12px 3px 0;color:var(--secondary-text-color)">${escape(name)}</td><td>${escape(value)}</td></tr>`)
      .join("");
    return `<div style="display:flex;gap:12px;margin-bottom:12px">${top}</div>
      ${a.dry_run ? `<div style="margin-bottom:8px">(${t.dry})</div>` : ""}
      <table style="width:100%;border-collapse:collapse">${body}</table>`;
  }
}

customElements.define("home-or-away-diagnostics", HomeOrAwayDiagnostics);
window.customCards = window.customCards || [];
window.customCards.push({
  type: "home-or-away-diagnostics",
  name: "Home Or Away Diagnostics",
  description: "Live state of doors, lock, phone signal and more.",
});
