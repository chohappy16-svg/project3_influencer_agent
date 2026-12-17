import React, { useState } from 'react';
import {
  LayoutGrid,
  Users,
  Dna,
  Settings,
  ShieldCheck,
  LogOut,
  Menu,
  X,
} from 'lucide-react';
import { BrandLogo } from './BrandLogo';

export default function WorkspaceLayout({
  user,
  activeMenu,
  onNavigate,
  campaignCount = 0,
  breadcrumb = '캠페인 대시보드',
  onLogout,
  children,
}) {
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  const isAdmin = (user?.role || '').toUpperCase() === 'ADMIN';

  const navItems = [
    { id: 'campaigns', label: '캠페인', icon: LayoutGrid, badge: campaignCount },
    { id: 'approved', label: '진행 후보', icon: Users },
    { id: 'dna', label: '브랜드 DNA', icon: Dna },
    { id: 'settings', label: '설정', icon: Settings },
    ...(isAdmin ? [{ id: 'admin', label: '관리자 콘솔', icon: ShieldCheck }] : []),
  ];

  const handleNavClick = (id) => {
    setMobileMenuOpen(false);
    onNavigate(id);
  };

  const sidebarContent = (
    <>
      <div className="p-5">
        {/* Logo + Mobile Close */}
        <div className="mb-6 flex items-center justify-between gap-2">
          <div className="cursor-pointer" onClick={() => handleNavClick('campaigns')}>
            <BrandLogo dark showSubtext />
          </div>
          <button
            type="button"
            onClick={() => setMobileMenuOpen(false)}
            aria-label="메뉴 닫기"
            className="lg:hidden p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-white/10 transition"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Workspace Box */}
        <div className="p-3 rounded-xl bg-white/5 border border-white/10 mb-6">
          <div className="text-[10px] text-slate-400 font-medium">워크스페이스</div>
          <div className="text-sm font-bold text-white mt-0.5 truncate">
            {user?.company_name || '내 워크스페이스'}
          </div>
        </div>

        {/* Navigation */}
        <div className="text-[10px] font-bold tracking-widest text-slate-500 uppercase px-2 mb-2">
          WORKSPACE
        </div>
        <nav className="space-y-1">
          {navItems.map((item) => {
            const Icon = item.icon;
            const isActive = activeMenu === item.id;
            return (
              <button
                key={item.id}
                onClick={() => handleNavClick(item.id)}
                className={`w-full flex items-center justify-between px-3 py-2.5 rounded-xl text-sm font-medium transition ${isActive
                    ? 'bg-white text-brand-navy font-bold shadow-sm'
                    : 'text-slate-300 hover:bg-white/5 hover:text-white'
                  }`}
              >
                <span className="flex items-center gap-2.5">
                  <Icon className={`w-4 h-4 ${isActive ? 'text-brand-sky' : 'text-slate-400'}`} />
                  {item.label}
                </span>
                {item.badge !== undefined && (
                  <span
                    className={`text-xs px-1.5 py-0.5 rounded-md font-bold ${isActive ? 'bg-slate-100 text-brand-navy' : 'text-slate-400'
                      }`}
                  >
                    {item.badge}
                  </span>
                )}
              </button>
            );
          })}
        </nav>
      </div>

      {/* Bottom Area */}
      <div className="p-4">
        {/* User Profile & Logout */}
        <div className="pt-3 border-t border-white/10 flex items-center justify-between px-1">
          <div className="min-w-0">
            <div className="text-xs font-bold text-white truncate">{user?.company_name || '마케터'}</div>
            <div className="text-[11px] text-slate-400 truncate">{user?.email || 'marketer@influenceops.ai'}</div>
          </div>
          <button
            onClick={onLogout}
            title="로그아웃"
            className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-white/10 transition"
          >
            <LogOut className="w-4 h-4" />
          </button>
        </div>
      </div>
    </>
  );

  return (
    <div className="min-h-screen flex bg-brand-bg">
      {/* Desktop Left Dark Sidebar */}
      <aside className="hidden lg:flex w-[240px] shrink-0 bg-[#0F172A] text-slate-300 flex-col justify-between sticky top-0 h-screen">
        {sidebarContent}
      </aside>

      {/* Mobile Slide-Over Drawer */}
      {mobileMenuOpen && (
        <div
          className="fixed inset-0 z-50 lg:hidden flex"
          onClick={() => setMobileMenuOpen(false)}
        >
          <div className="fixed inset-0 bg-slate-900/60 backdrop-blur-[1px]" />
          <aside
            className="relative z-10 w-[260px] max-w-[82vw] bg-[#0F172A] text-slate-300 flex flex-col justify-between h-full shadow-2xl overflow-y-auto"
            onClick={(e) => e.stopPropagation()}
          >
            {sidebarContent}
          </aside>
        </div>
      )}

      {/* Main Content Area */}
      <div className="flex-1 flex flex-col min-w-0">
        {/* Top Bar */}
        <header className="h-14 bg-white border-b border-slate-200/80 px-4 sm:px-6 lg:px-8 flex items-center justify-between gap-2 sticky top-0 z-20">
          <div className="flex items-center gap-2 min-w-0 text-xs text-slate-400">
            <button
              type="button"
              onClick={() => setMobileMenuOpen(true)}
              aria-label="메뉴 열기"
              className="lg:hidden p-1.5 -ml-1 rounded-lg text-slate-600 hover:text-brand-navy hover:bg-slate-100 transition shrink-0"
            >
              <Menu className="w-5 h-5" />
            </button>
            <span className="hidden sm:inline shrink-0">워크스페이스</span>
            <span className="hidden sm:inline shrink-0">/</span>
            <span className="text-brand-navy font-semibold truncate">{breadcrumb}</span>
          </div>

          <div className="flex items-center gap-3 shrink-0">
            <div className="flex items-center gap-1.5 text-xs font-medium text-slate-600 whitespace-nowrap">
              <span className="w-2 h-2 rounded-full bg-brand-mint" />
              <span className="hidden sm:inline">브랜드 DNA 연결됨</span>
              <span className="sm:hidden">DNA 연결</span>
            </div>
          </div>
        </header>

        {/* Page Body */}
        <main className="flex-1 p-4 sm:p-6 lg:p-8 max-w-[1400px] w-full mx-auto">{children}</main>

        {/* Footer */}
        <footer className="px-4 sm:px-6 lg:px-8 py-4 border-t border-slate-200/60 text-[11px] text-slate-400 flex flex-col sm:flex-row items-start sm:items-center justify-between gap-1">
          <span>InfluenceOps · 브랜드 인플루언서 섭외 의사결정 파트너</span>
          <span>InfluenceOps / 브랜드에 맞는 선택의 기준</span>
        </footer>
      </div>
    </div>
  );
}
