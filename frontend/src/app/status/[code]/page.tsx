import { StatusPage } from "@/components/common/status-page";
import { STATUS } from "@/lib/status";

// One address per code, e.g. /status/503, for a web server's own error pages.
export const dynamicParams = false;

export const metadata = { robots: { index: false } };

export const generateStaticParams = () => Object.keys(STATUS).map((code) => ({ code }));

export default async function Page({ params }: { params: Promise<{ code: string }> }) {
  return <StatusPage code={Number((await params).code)} fullScreen />;
}
