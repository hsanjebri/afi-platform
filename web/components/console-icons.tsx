import {
  mdiAccountSearchOutline,
  mdiAlertCircleOutline,
  mdiArrowLeft,
  mdiArrowUp,
  mdiCreationOutline,
  mdiInformationOutline,
  mdiPlus,
  mdiMenu,
  mdiMicrophone,
  mdiPlay,
  mdiPause,
  mdiWeatherSunny,
  mdiBellAlertOutline,
  mdiBellOutline,
  mdiCalendar,
  mdiCalendarMonthOutline,
  mdiCalendarCheckOutline,
  mdiClipboardEditOutline,
  mdiNewspaperVariantOutline,
  mdiCashMultiple,
  mdiChartLine,
  mdiCheckCircleOutline,
  mdiClipboardListOutline,
  mdiFileDocumentMultipleOutline,
  mdiFileSign,
  mdiFilterVariant,
  mdiLightbulbOnOutline,
  mdiLogout,
  mdiMessageTextOutline,
  mdiProgressClock,
  mdiScaleBalance,
  mdiShieldAccountOutline,
  mdiTimerSandComplete,
  mdiViewGridOutline,
} from "@mdi/js";

/**
 * Material Design Icons (the set used by the Star Admin template), drawn from @mdi/js path data so
 * nothing is fetched at run time. Decorative only: every icon sits next to a visible label.
 */
const PATHS = {
  dashboard: mdiViewGridOutline,
  alerts: mdiBellOutline,
  sessions: mdiCalendarMonthOutline,
  execution: mdiChartLine,
  legal: mdiScaleBalance,
  rassed: mdiFileDocumentMultipleOutline,
  dalila: mdiMessageTextOutline,
  admin: mdiShieldAccountOutline,
  calendar: mdiCalendar,
  signOut: mdiLogout,
  inProgress: mdiClipboardListOutline,
  evaluation: mdiAccountSearchOutline,
  alertActive: mdiBellAlertOutline,
  expired: mdiTimerSandComplete,
  back: mdiArrowLeft,
  idea: mdiLightbulbOnOutline,
  ok: mdiCheckCircleOutline,
  warning: mdiAlertCircleOutline,
  money: mdiCashMultiple,
  progress: mdiProgressClock,
  contract: mdiFileSign,
  filter: mdiFilterVariant,
  send: mdiArrowUp,
  newChat: mdiPlus,
  sparkle: mdiCreationOutline,
  info: mdiInformationOutline,
  menu: mdiMenu,
  mic: mdiMicrophone,
  plan: mdiCalendarCheckOutline,
  prepare: mdiClipboardEditOutline,
  watch: mdiNewspaperVariantOutline,
  play: mdiPlay,
  pause: mdiPause,
  sun: mdiWeatherSunny,
} as const;

export type ConsoleIconName = keyof typeof PATHS;

export function ConsoleIcon({ name, size = 20 }: { name: ConsoleIconName; size?: number }) {
  return (
    <svg
      className="console-icon"
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="currentColor"
      aria-hidden="true"
      focusable="false"
    >
      <path d={PATHS[name]} />
    </svg>
  );
}
