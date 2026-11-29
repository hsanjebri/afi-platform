import { getTranslations } from "next-intl/server";
import { Link } from "@/i18n/navigation";

export default async function Page() {
  const t = await getTranslations("pages");
  return (
    <>
      <p className="placeholder">{t("admin")}</p>
      <p>
        <Link href="/admin/modules">{t("adminModulesLink")}</Link>
      </p>
    </>
  );
}
