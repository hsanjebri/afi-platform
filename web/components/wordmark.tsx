/** The bilingual name, both scripts always shown, the page's own language first. */
export function Wordmark({ locale, size = "large" }: { locale: string; size?: "large" | "small" }) {
  const ar = (
    <span lang="ar" className="wordmark-ar">
      رصد
    </span>
  );
  const fr = (
    <span lang="fr" className="wordmark-fr">
      Rassed
    </span>
  );
  return (
    <p className={`wordmark wordmark-${size}`}>
      {locale === "ar" ? ar : fr}
      {locale === "ar" ? fr : ar}
    </p>
  );
}
