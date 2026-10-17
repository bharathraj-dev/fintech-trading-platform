"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import type { ReactNode } from "react";
import { useEffect } from "react";
import { clearToken } from "../lib/auth";
import { Button } from "./ui/Button";

const links = [["/dashboard", "Dashboard"], ["/markets", "Markets"], ["/orders", "Orders"], ["/portfolio", "Portfolio"]];

export function AppShell({ children }: { children: ReactNode }) {
    const pathname = usePathname();
    const router = useRouter();
    useEffect(() => { const handleExpired = () => router.push("/login"); window.addEventListener("northstar:auth-expired", handleExpired); return () => window.removeEventListener("northstar:auth-expired", handleExpired); }, [router]);
    return <div className="shell"><aside className="sidebar"><Link className="brand" href="/dashboard">Northstar<small>simulated markets</small></Link><nav className="nav">{links.map(([href, label]) => <Link className={pathname.startsWith(href) ? "active" : ""} href={href} key={href}>{label}</Link>)}</nav><Button className="secondary" onClick={() => { clearToken(); router.push("/login"); }}>Sign out</Button></aside><main className="main">{children}</main></div>;
}