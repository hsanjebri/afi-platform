/**
 * The screen's own words, in French and Arabic. Only the chrome lives here: the labels, answers, scores and
 * « simulé » flags of Dalila come from the API and are rendered as written (`labelOf`), never translated or
 * rewritten by the app. `{name}` marks a value filled in by `t`.
 */
import type { ApiError } from "./api";
import type { Lang } from "./dalila";

export type CopyKey =
  | "start"
  | "consentTitle"
  | "consentBody"
  | "consentAccept"
  | "listening"
  | "transcriptHeard"
  | "send"
  | "cancel"
  | "handsFree"
  | "handsFreeOn"
  | "handsFreeOff"
  | "voiceHeard"
  | "heardBeforeSend"
  | "simulated"
  | "modelWritten"
  | "codeWritten"
  | "errorConsent"
  | "errorRateLimit"
  | "errorTooLong"
  | "errorAudio"
  | "errorUnavailable"
  | "errorNetwork"
  | "errorInvalid"
  | "retry"
  | "forget"
  | "settings"
  | "language"
  | "apiMissing"
  | "candidates"
  | "noAudio"
  | "appName"
  // screen chrome added with the screen (U5): the plan's list above is kept, these only label what it draws
  | "holdToTalk"
  | "transcribing"
  | "thinking"
  | "resuming"
  | "areaLabel"
  | "rankLabel"
  | "lotLabel"
  | "areaValue"
  | "areaUnknown"
  | "scoreValue"
  | "none"
  | "humansDecide"
  | "errorPermission"
  | "nothingHeard"
  | "tagZONE"
  | "tagLOT"
  | "tagCHOIX"
  | "tagPDF"
  | "pdfSoon";

export const COPY: Record<Lang, Record<CopyKey, string>> = {
  fr: {
    start: "Commencer",
    consentTitle: "Avant de parler",
    consentBody:
      "Le micro n’écoute que lorsque vous le décidez. Votre voix est envoyée à la plateforme pour être transcrite, puis le texte vous est montré avant d’être utilisé. L’application ne garde ni l’audio ni la transcription.",
    consentAccept: "J’ai compris, activer le micro",
    listening: "Je vous écoute…",
    transcriptHeard: "J’ai compris : « {text} »",
    send: "Envoyer",
    cancel: "Annuler",
    handsFree: "Mains libres",
    handsFreeOn: "Mains libres activé : envoi dans {n} s",
    handsFreeOff: "Mains libres désactivé",
    voiceHeard: "Ce que Dalila a entendu",
    heardBeforeSend: "Vérifiez le texte avant l’envoi.",
    simulated: "« simulé »",
    modelWritten: "Introduction écrite par le modèle, cartes calculées par la plateforme",
    codeWritten: "Réponse écrite par la plateforme",
    errorConsent: "Le consentement vocal est nécessaire pour utiliser le micro.",
    errorRateLimit: "Trop de demandes vocales : réessayez dans une minute.",
    errorTooLong: "Enregistrement trop long : parlez moins de 30 secondes.",
    errorAudio: "Le format audio n’a pas été accepté. Réessayez.",
    errorUnavailable: "Le service ne répond pas pour le moment. Réessayez dans un instant.",
    errorNetwork: "Pas de connexion à la plateforme. Vérifiez le réseau.",
    errorInvalid: "La demande n’a pas été comprise. Choisissez un bouton ou reformulez.",
    retry: "Réessayer",
    forget: "Oublier cette conversation",
    settings: "Réglages",
    language: "Langue",
    apiMissing:
      "L’adresse de l’API n’est pas configurée (EXPO_PUBLIC_API_URL). Elle doit être joignable depuis ce téléphone.",
    candidates: "{n} lots correspondent à votre demande.",
    noAudio: "Réponse affichée sans voix.",
    appName: "Dalila",
    holdToTalk: "Maintenez pour parler",
    transcribing: "Transcription…",
    thinking: "Je cherche…",
    resuming: "Reprise de la conversation…",
    areaLabel: "Surface souhaitée",
    rankLabel: "Rang {rank}",
    lotLabel: "Lot {id}",
    areaValue: "Surface {area}",
    areaUnknown: "Surface non enregistrée",
    scoreValue: "Score {score} sur {max}",
    none: "Aucun lot ne correspond à cette zone et à cette surface.",
    humansDecide: "Aucune attribution n’est faite ici : une personne de l’AFI décide.",
    errorPermission: "L’accès au micro est refusé. Autorisez-le dans les réglages du téléphone.",
    nothingHeard: "Je n’ai rien entendu. Réessayez.",
    tagZONE: "Zone",
    tagLOT: "Lot",
    tagCHOIX: "Votre choix",
    tagPDF: "Fiche PDF",
    pdfSoon: "bientôt",
  },
  ar: {
    start: "ابدأوا",
    consentTitle: "قبل التحدث",
    consentBody:
      "لا يستمع الميكروفون إلا عندما تقرّرون ذلك. يُرسل صوتكم إلى المنصة لتحويله إلى نص، ثم يُعرض عليكم النص قبل استعماله. لا يحتفظ التطبيق بالصوت ولا بالنص.",
    consentAccept: "فهمت، تفعيل الميكروفون",
    listening: "أستمع إليكم…",
    transcriptHeard: "فهمتُ: «{text}»",
    send: "إرسال",
    cancel: "إلغاء",
    handsFree: "دون استعمال اليدين",
    handsFreeOn: "وضع دون استعمال اليدين مفعّل: الإرسال بعد {n} ث",
    handsFreeOff: "وضع دون استعمال اليدين متوقف",
    voiceHeard: "ما سمعته دليلة",
    heardBeforeSend: "تحققوا من النص قبل الإرسال.",
    simulated: "« محاكاة »",
    modelWritten: "مقدمة كتبها النموذج، والبطاقات حسبتها المنصة",
    codeWritten: "جواب أعدّته المنصة",
    errorConsent: "الموافقة الصوتية لازمة لاستعمال الميكروفون.",
    errorRateLimit: "طلبات صوتية كثيرة: أعيدوا المحاولة بعد دقيقة.",
    errorTooLong: "التسجيل طويل جدا: تحدثوا أقل من 30 ثانية.",
    errorAudio: "لم تُقبل صيغة الصوت. أعيدوا المحاولة.",
    errorUnavailable: "الخدمة لا تستجيب حاليا. أعيدوا المحاولة بعد قليل.",
    errorNetwork: "لا اتصال بالمنصة. تحققوا من الشبكة.",
    errorInvalid: "لم يُفهم الطلب. اختاروا أحد الأزرار أو أعيدوا الصياغة.",
    retry: "إعادة المحاولة",
    forget: "نسيان هذه المحادثة",
    settings: "الإعدادات",
    language: "اللغة",
    apiMissing:
      "عنوان الواجهة غير مضبوط (EXPO_PUBLIC_API_URL). يجب أن يكون الوصول إليه ممكنا من هذا الهاتف.",
    candidates: "{n} أقساط مطابقة لطلبكم.",
    noAudio: "الجواب معروض دون صوت.",
    appName: "دليلة",
    holdToTalk: "اضغطوا مطوّلا للتحدث",
    transcribing: "جارٍ تحويل الصوت إلى نص…",
    thinking: "أبحث…",
    resuming: "جارٍ استئناف المحادثة…",
    areaLabel: "المساحة المطلوبة",
    rankLabel: "الرتبة {rank}",
    lotLabel: "القسط {id}",
    areaValue: "المساحة {area}",
    areaUnknown: "المساحة غير مسجلة",
    scoreValue: "النقطة {score} من {max}",
    none: "لا يوجد أي قسط مطابق لهذه المنطقة وهذه المساحة.",
    humansDecide: "لا يتم أي حجز هنا: شخص من الوكالة يقرّر.",
    errorPermission: "تم رفض الوصول إلى الميكروفون. اسمحوا به من إعدادات الهاتف.",
    nothingHeard: "لم أسمع شيئا. أعيدوا المحاولة.",
    tagZONE: "المنطقة",
    tagLOT: "القسط",
    tagCHOIX: "اختياركم",
    tagPDF: "بطاقة PDF",
    pdfSoon: "قريبًا",
  },
};

/** The text of `key` in `lang`, with each `{name}` replaced by its value (left as written when none is given). */
export function t(lang: Lang, key: CopyKey, values: Record<string, string | number> = {}): string {
  return COPY[lang][key].replace(/\{(\w+)\}/g, (whole, name: string) =>
    Object.prototype.hasOwnProperty.call(values, name) ? String(values[name]) : whole,
  );
}

/** The copy key that words an error the screen can show. Server errors read as unavailable. */
export type ScreenError = ApiError | "permission" | "config" | "nothing_heard";

export function errorKey(error: ScreenError): CopyKey {
  switch (error) {
    case "network":
      return "errorNetwork";
    case "invalid":
      return "errorInvalid";
    case "consent":
      return "errorConsent";
    case "rate_limit":
      return "errorRateLimit";
    case "too_long":
      return "errorTooLong";
    case "unsupported_audio":
      return "errorAudio";
    case "permission":
      return "errorPermission";
    case "config":
      return "apiMissing";
    case "nothing_heard":
      return "nothingHeard";
    case "unavailable":
    case "server":
      return "errorUnavailable";
  }
}

/** The language of the screen: the visitor's saved choice wins, then the phone's language, then French. */
export function resolveLang(saved: string | null, deviceLanguageCode: string | null): Lang {
  if (saved === "fr" || saved === "ar") return saved;
  return deviceLanguageCode === "ar" ? "ar" : "fr";
}

/** The text direction of a component; set per component, never through a global RTL switch (it needs a reload). */
export function textDirection(lang: Lang): { writingDirection: "ltr" | "rtl"; textAlign: "left" | "right" } {
  return isRtl(lang) ? { writingDirection: "rtl", textAlign: "right" } : { writingDirection: "ltr", textAlign: "left" };
}

/** Arabic is written right to left; the screen sets the direction per component, never globally. */
export function isRtl(lang: Lang): boolean {
  return lang === "ar";
}
