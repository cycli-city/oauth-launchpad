import Link from "next/link";

import { Problem } from "@/components/problem";

export default function NotFound() {
  return (
    <Problem title="There's nothing at this address">
      <p>The guide or run may have been removed, or the link may be cut short.</p>
      <Link href="/" className="btn mt-6">
        Look up an app
      </Link>
    </Problem>
  );
}
