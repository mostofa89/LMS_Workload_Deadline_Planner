"use client";

import Link from "next/link";

import { useAccount } from "../account";
import { pagesFor } from "../pages";

export default function Dashboard() {
  const { me } = useAccount();

  if (!me) {
    return null;
  }

  return (
    <>
      <h1>Dashboard</h1>

      <p>
        Signed in as <strong>{me.full_name}</strong> (
        {me.roles.join(", ").replaceAll("_", " ")})
      </p>

      {pagesFor(me)
        .filter(([url]) => url !== "/dashboard")
        .map(([url, label]) => (
          <Link key={url} href={url} className="card">
            {label}
          </Link>
        ))}
    </>
  );
}
