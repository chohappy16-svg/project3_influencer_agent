import React, { useState, useEffect, useCallback } from 'react';
import {
  ShieldCheck,
  Users,
  FolderKanban,
  UserCheck,
  Cpu,
  RefreshCw,
  Search,
  AlertCircle,
  CheckCircle2,
  Ban,
} from 'lucide-react';
import { adminApi } from '../api/client';

function formatNumber(n) {
  return Number(n || 0).toLocaleString('ko-KR');
}

function formatDate(iso) {
  if (!iso) return '-';
  try {
    return new Date(iso).toLocaleDateString('ko-KR', {
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
    });
  } catch {
    return String(iso).slice(0, 10);
  }
}

export default function AdminDashboardPage({ user, onBack }) {
  const isAdmin = (user?.role || '').toUpperCase() === 'ADMIN';

  const [activeTab, setActiveTab] = useState('users'); // 'users' | 'campaigns' | 'models' | 'audit'
  const [overview, setOverview] = useState(null);
  const [users, setUsers] = useState([]);
  const [campaigns, setCampaigns] = useState([]);
  const [auditLogs, setAuditLogs] = useState([]);
  const [searchQuery, setSearchQuery] = useState('');
  const [includeDeleted, setIncludeDeleted] = useState(false);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [updatingUserId, setUpdatingUserId] = useState(null);
  const [toast, setToast] = useState('');

  const showToast = (msg) => {
    setToast(msg);
    setTimeout(() => setToast(''), 3000);
  };

  const fetchAll = useCallback(
    async (q = searchQuery, showDeleted = includeDeleted) => {
      if (!isAdmin) {
        setLoading(false);
        return;
      }
      setLoading(true);
      setError('');
      try {
        const [ov, userList, campList, logList] = await Promise.all([
          adminApi.getOverview(),
          adminApi.listUsers(q),
          adminApi.listCampaigns(showDeleted),
          adminApi.listAuditLogs(100),
        ]);
        setOverview(ov);
        setUsers(userList);
        setCampaigns(campList);
        setAuditLogs(logList);
      } catch (err) {
        const msg = err?.response?.data?.detail || '관리자 데이터를 불러오지 못했습니다.';
        setError(msg);
      } finally {
        setLoading(false);
      }
    },
    [isAdmin, searchQuery, includeDeleted]
  );

  useEffect(() => {
    fetchAll();
  }, [fetchAll]);

  const handleToggleRole = async (targetUser) => {
    const nextRole = targetUser.role === 'ADMIN' ? 'USER' : 'ADMIN';
    setUpdatingUserId(targetUser.id);
    try {
      const updated = await adminApi.updateUser(targetUser.id, { role: nextRole });
      setUsers((prev) => prev.map((u) => (u.id === updated.id ? updated : u)));
      const [ov, logs] = await Promise.all([adminApi.getOverview(), adminApi.listAuditLogs(100)]);
      setOverview(ov);
      setAuditLogs(logs);
      showToast(`${targetUser.email} 권한이 ${nextRole}(으)로 변경되었습니다.`);
    } catch (err) {
      showToast(err?.response?.data?.detail || '권한 변경에 실패했습니다.');
    } finally {
      setUpdatingUserId(null);
    }
  };

  const handleToggleActive = async (targetUser) => {
    const nextActive = !targetUser.is_active;
    setUpdatingUserId(targetUser.id);
    try {
      const updated = await adminApi.updateUser(targetUser.id, { is_active: nextActive });
      setUsers((prev) => prev.map((u) => (u.id === updated.id ? updated : u)));
      const [ov, logs] = await Promise.all([adminApi.getOverview(), adminApi.listAuditLogs(100)]);
      setOverview(ov);
      setAuditLogs(logs);
      showToast(
        `${targetUser.email} 계정이 ${nextActive ? '활성화' : '비활성화(정지)'}되었습니다.`
      );
    } catch (err) {
      showToast(err?.response?.data?.detail || '계정 상태 변경에 실패했습니다.');
    } finally {
      setUpdatingUserId(null);
    }
  };

  if (!isAdmin) {
    return (
      <div className="max-w-xl mx-auto mt-16 bg-white rounded-2xl border border-slate-200 p-8 text-center shadow-sm">
        <div className="w-12 h-12 rounded-2xl bg-rose-50 text-rose-600 flex items-center justify-center mx-auto mb-4">
          <AlertCircle className="w-6 h-6" />
        </div>
        <h2 className="text-lg font-bold text-brand-navy">관리자 권한이 필요합니다</h2>
        <p className="text-sm text-slate-500 mt-2">
          이 페이지는 <code className="px-1.5 py-0.5 bg-slate-100 rounded text-xs">ADMIN</code> 권한이 부여된 계정만 접근할 수 있습니다.
        </p>
        <button
          type="button"
          onClick={onBack}
          className="mt-6 px-4 py-2 rounded-xl bg-brand-navy text-white text-sm font-semibold hover:bg-slate-800 transition"
        >
          캠페인 대시보드로 돌아가기
        </button>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <div className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-brand-navy text-white text-xs font-bold mb-2">
            <ShieldCheck className="w-3.5 h-3.5 text-brand-sky" />
            ADMIN CONSOLE
          </div>
          <h1 className="text-2xl font-extrabold text-brand-navy tracking-tight">
            관리자 운영 콘솔
          </h1>
          <p className="text-sm text-slate-500 mt-0.5">
            전체 회원 권한·활성 상태, 캠페인 진행 현황 및 AI 모델별 토큰·비용을 통합 관제합니다.
          </p>
        </div>

        <button
          type="button"
          onClick={() => fetchAll(searchQuery, includeDeleted)}
          disabled={loading}
          className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-white border border-slate-200 text-sm font-semibold text-slate-700 hover:bg-slate-50 transition shadow-sm disabled:opacity-50 self-start sm:self-auto"
        >
          <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
          새로고침
        </button>
      </div>

      {/* Toast */}
      {toast && (
        <div className="px-4 py-3 rounded-xl bg-brand-navy text-white text-sm font-medium flex items-center gap-2 shadow-sm">
          <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0" />
          <span>{toast}</span>
        </div>
      )}

      {/* Error */}
      {error && (
        <div className="px-4 py-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-sm font-medium flex items-center gap-2">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* 4 KPI Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm">
          <div className="flex items-center justify-between text-xs font-semibold text-slate-500">
            <span>전체 회원</span>
            <Users className="w-4 h-4 text-brand-sky" />
          </div>
          <div className="text-2xl font-extrabold text-brand-navy mt-2">
            {formatNumber(overview?.total_users)}명
          </div>
          <div className="text-xs text-slate-500 mt-1">
            활성 {formatNumber(overview?.active_users)}명 · 관리자 {formatNumber(overview?.admin_users)}명
          </div>
        </div>

        <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm">
          <div className="flex items-center justify-between text-xs font-semibold text-slate-500">
            <span>전체 캠페인</span>
            <FolderKanban className="w-4 h-4 text-brand-sky" />
          </div>
          <div className="text-2xl font-extrabold text-brand-navy mt-2">
            {formatNumber(overview?.total_campaigns)}건
          </div>
          <div className="text-xs text-slate-500 mt-1">
            활성 {formatNumber(overview?.active_campaigns)}건 (휴지통 제외)
          </div>
        </div>

        <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm">
          <div className="flex items-center justify-between text-xs font-semibold text-slate-500">
            <span>누적 분석 후보</span>
            <UserCheck className="w-4 h-4 text-emerald-500" />
          </div>
          <div className="text-2xl font-extrabold text-brand-navy mt-2">
            {formatNumber(overview?.total_candidates)}명
          </div>
          <div className="text-xs text-slate-500 mt-1">
            선정 승인 {formatNumber(overview?.approved_candidates)}명
          </div>
        </div>

        <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm">
          <div className="flex items-center justify-between text-xs font-semibold text-slate-500">
            <span>누적 AI 토큰 & 추정 비용</span>
            <Cpu className="w-4 h-4 text-amber-500" />
          </div>
          <div className="text-2xl font-extrabold text-brand-navy mt-2">
            ₩{formatNumber(Math.round(overview?.total_cost_krw || 0))}
          </div>
          <div className="text-xs text-slate-500 mt-1">
            {formatNumber(overview?.total_tokens)} tokens (${Number(overview?.total_cost_usd || 0).toFixed(4)})
          </div>
        </div>
      </div>

      {/* Tabs */}
      <div className="bg-white rounded-2xl border border-slate-200 shadow-sm overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-3 px-5 py-3.5 border-b border-slate-200 bg-slate-50/70">
          <div className="flex items-center gap-2">
            {[
              { id: 'users', label: `회원 & 권한 관리 (${users.length})` },
              { id: 'campaigns', label: `전체 캠페인 모니터링 (${campaigns.length})` },
              { id: 'models', label: `AI 모델별 비용·성능 (${overview?.model_breakdown?.length || 0})` },
              { id: 'audit', label: `감사 로그 (${auditLogs.length})` },
            ].map((tab) => (
              <button
                key={tab.id}
                type="button"
                onClick={() => setActiveTab(tab.id)}
                className={`px-3.5 py-2 rounded-xl text-xs font-bold transition ${
                  activeTab === tab.id
                    ? 'bg-brand-navy text-white shadow-sm'
                    : 'text-slate-600 hover:bg-slate-200/70'
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>

          {activeTab === 'users' && (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                fetchAll(searchQuery, includeDeleted);
              }}
              className="flex items-center gap-2"
            >
              <div className="relative">
                <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder="이메일·회사명 검색"
                  className="pl-8 pr-3 py-1.5 text-xs rounded-lg border border-slate-200 bg-white focus:outline-none focus:ring-2 focus:ring-brand-sky/40 w-48"
                />
              </div>
              <button
                type="submit"
                className="px-3 py-1.5 rounded-lg bg-slate-800 text-white text-xs font-semibold hover:bg-slate-700 transition"
              >
                검색
              </button>
            </form>
          )}

          {activeTab === 'campaigns' && (
            <label className="inline-flex items-center gap-2 text-xs font-medium text-slate-600 cursor-pointer">
              <input
                type="checkbox"
                checked={includeDeleted}
                onChange={(e) => setIncludeDeleted(e.target.checked)}
                className="rounded border-slate-300 text-brand-sky focus:ring-brand-sky"
              />
              휴지통 캠페인 포함
            </label>
          )}
        </div>

        {/* Tab 1: Users */}
        {activeTab === 'users' && (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse text-sm">
              <thead>
                <tr className="border-b border-slate-200 text-xs text-slate-500 bg-slate-50/40">
                  <th className="py-3 px-4 font-semibold">회원</th>
                  <th className="py-3 px-4 font-semibold">권한</th>
                  <th className="py-3 px-4 font-semibold">상태</th>
                  <th className="py-3 px-4 font-semibold text-right">캠페인 / 후보</th>
                  <th className="py-3 px-4 font-semibold text-right">토큰 / 추정 비용</th>
                  <th className="py-3 px-4 font-semibold">가입일</th>
                  <th className="py-3 px-4 font-semibold text-right">관리</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {users.length === 0 ? (
                  <tr>
                    <td colSpan={7} className="py-10 text-center text-sm text-slate-400">
                      조회된 회원이 없습니다.
                    </td>
                  </tr>
                ) : (
                  users.map((u) => {
                    const isSelf = u.id === user?.user_id;
                    const busy = updatingUserId === u.id;
                    return (
                      <tr key={u.id} className="hover:bg-slate-50/60 transition">
                        <td className="py-3.5 px-4">
                          <div className="font-semibold text-brand-navy flex items-center gap-1.5">
                            <span>{u.email}</span>
                            {isSelf && (
                              <span className="text-[10px] px-1.5 py-0.5 rounded bg-sky-100 text-sky-700 font-bold">
                                나
                              </span>
                            )}
                          </div>
                          <div className="text-xs text-slate-500">{u.company_name || '워크스페이스 미설정'}</div>
                        </td>
                        <td className="py-3.5 px-4">
                          <span
                            className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-bold ${
                              u.role === 'ADMIN'
                                ? 'bg-brand-navy text-white'
                                : 'bg-slate-100 text-slate-600'
                            }`}
                          >
                            {u.role}
                          </span>
                        </td>
                        <td className="py-3.5 px-4">
                          <span
                            className={`inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-xs font-bold ${
                              u.is_active
                                ? 'bg-emerald-50 text-emerald-700'
                                : 'bg-rose-50 text-rose-700'
                            }`}
                          >
                            {u.is_active ? (
                              <>
                                <CheckCircle2 className="w-3 h-3" /> 활성
                              </>
                            ) : (
                              <>
                                <Ban className="w-3 h-3" /> 정지
                              </>
                            )}
                          </span>
                        </td>
                        <td className="py-3.5 px-4 text-right text-xs text-slate-700 font-medium">
                          {formatNumber(u.campaign_count)}건 / {formatNumber(u.candidate_count)}명
                        </td>
                        <td className="py-3.5 px-4 text-right text-xs">
                          <div className="font-semibold text-brand-navy">
                            ₩{formatNumber(Math.round(u.total_cost_krw))}
                          </div>
                          <div className="text-slate-400">{formatNumber(u.total_tokens)} tok</div>
                        </td>
                        <td className="py-3.5 px-4 text-xs text-slate-500">
                          {formatDate(u.created_at)}
                        </td>
                        <td className="py-3.5 px-4 text-right">
                          <div className="inline-flex items-center gap-1.5">
                            <button
                              type="button"
                              disabled={isSelf || busy}
                              onClick={() => handleToggleRole(u)}
                              className="px-2.5 py-1 rounded-lg border border-slate-200 text-xs font-semibold text-slate-700 hover:bg-slate-100 transition disabled:opacity-40 disabled:cursor-not-allowed"
                            >
                              {u.role === 'ADMIN' ? 'USER로 변경' : 'ADMIN 승격'}
                            </button>
                            <button
                              type="button"
                              disabled={isSelf || busy}
                              onClick={() => handleToggleActive(u)}
                              className={`px-2.5 py-1 rounded-lg text-xs font-semibold transition disabled:opacity-40 disabled:cursor-not-allowed ${
                                u.is_active
                                  ? 'bg-rose-50 text-rose-700 hover:bg-rose-100'
                                  : 'bg-emerald-50 text-emerald-700 hover:bg-emerald-100'
                              }`}
                            >
                              {u.is_active ? '정지' : '복구'}
                            </button>
                          </div>
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        )}

        {/* Tab 2: Campaigns */}
        {activeTab === 'campaigns' && (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse text-sm">
              <thead>
                <tr className="border-b border-slate-200 text-xs text-slate-500 bg-slate-50/40">
                  <th className="py-3 px-4 font-semibold">캠페인 / 제품</th>
                  <th className="py-3 px-4 font-semibold">소유자</th>
                  <th className="py-3 px-4 font-semibold">상태</th>
                  <th className="py-3 px-4 font-semibold">AI 크리에이터 정책</th>
                  <th className="py-3 px-4 font-semibold text-right">후보 / 승인</th>
                  <th className="py-3 px-4 font-semibold">생성일</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {campaigns.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="py-10 text-center text-sm text-slate-400">
                      등록된 캠페인이 없습니다.
                    </td>
                  </tr>
                ) : (
                  campaigns.map((c) => (
                    <tr key={c.id} className="hover:bg-slate-50/60 transition">
                      <td className="py-3.5 px-4">
                        <div className="font-semibold text-brand-navy flex items-center gap-1.5">
                          <span>{c.title}</span>
                          {c.is_deleted && (
                            <span className="text-[10px] px-1.5 py-0.5 rounded bg-rose-100 text-rose-700 font-bold">
                              휴지통
                            </span>
                          )}
                        </div>
                        <div className="text-xs text-slate-500">{c.product_name || '-'}</div>
                      </td>
                      <td className="py-3.5 px-4 text-xs">
                        <div className="font-medium text-slate-700">{c.owner_email}</div>
                        <div className="text-slate-400">{c.owner_company || '-'}</div>
                      </td>
                      <td className="py-3.5 px-4">
                        <span className="inline-flex px-2.5 py-0.5 rounded-full text-xs font-bold bg-slate-100 text-slate-700">
                          {c.status}
                        </span>
                      </td>
                      <td className="py-3.5 px-4 text-xs text-slate-600">
                        {c.ai_creator_policy === 'ALLOW_AI_CREATOR' ? 'AI 계정 허용' : '실사 전용'}
                      </td>
                      <td className="py-3.5 px-4 text-right text-xs font-semibold text-brand-navy">
                        {formatNumber(c.total_candidates)}명 /{' '}
                        <span className="text-emerald-600">{formatNumber(c.approved_count)}명</span>
                      </td>
                      <td className="py-3.5 px-4 text-xs text-slate-500">
                        {formatDate(c.created_at)}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        )}

        {/* Tab 3: Model Breakdown */}
        {activeTab === 'models' && (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse text-sm">
              <thead>
                <tr className="border-b border-slate-200 text-xs text-slate-500 bg-slate-50/40">
                  <th className="py-3 px-4 font-semibold">AI 모델</th>
                  <th className="py-3 px-4 font-semibold text-right">호출 횟수</th>
                  <th className="py-3 px-4 font-semibold text-right">누적 토큰</th>
                  <th className="py-3 px-4 font-semibold text-right">평균 응답시간</th>
                  <th className="py-3 px-4 font-semibold text-right">추정 비용 (KRW / USD)</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {!overview?.model_breakdown?.length ? (
                  <tr>
                    <td colSpan={5} className="py-10 text-center text-sm text-slate-400">
                      아직 집계된 AI 모델 토큰 사용 기록이 없습니다.
                    </td>
                  </tr>
                ) : (
                  overview.model_breakdown.map((m) => (
                    <tr key={m.model_name} className="hover:bg-slate-50/60 transition">
                      <td className="py-3.5 px-4 font-semibold text-brand-navy">{m.model_name}</td>
                      <td className="py-3.5 px-4 text-right text-xs text-slate-700">
                        {formatNumber(m.calls)}회
                      </td>
                      <td className="py-3.5 px-4 text-right text-xs text-slate-700">
                        {formatNumber(m.total_tokens)}
                      </td>
                      <td className="py-3.5 px-4 text-right text-xs text-slate-700">
                        {Number(m.avg_latency_sec || 0).toFixed(2)}초
                      </td>
                      <td className="py-3.5 px-4 text-right text-xs">
                        <div className="font-bold text-brand-navy">
                          ₩{formatNumber(Math.round(m.estimated_cost_krw))}
                        </div>
                        <div className="text-slate-400">${Number(m.estimated_cost_usd || 0).toFixed(4)}</div>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        )}

        {/* Tab 4: Audit Logs (Append-Only) */}
        {activeTab === 'audit' && (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse text-sm">
              <thead>
                <tr className="border-b border-slate-200 text-xs text-slate-500 bg-slate-50/40">
                  <th className="py-3 px-4 font-semibold">시각</th>
                  <th className="py-3 px-4 font-semibold">행위 유형</th>
                  <th className="py-3 px-4 font-semibold">실행 관리자</th>
                  <th className="py-3 px-4 font-semibold">대상 회원</th>
                  <th className="py-3 px-4 font-semibold">변경 내역 (Before → After)</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {auditLogs.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="py-10 text-center text-sm text-slate-400">
                      아직 기록된 관리자 변경 감사 로그가 없습니다.
                    </td>
                  </tr>
                ) : (
                  auditLogs.map((log) => (
                    <tr key={log.id} className="hover:bg-slate-50/60 transition">
                      <td className="py-3.5 px-4 text-xs text-slate-500 whitespace-nowrap">
                        {log.created_at
                          ? new Date(log.created_at).toLocaleString('ko-KR')
                          : '-'}
                      </td>
                      <td className="py-3.5 px-4">
                        <span
                          className={`inline-flex px-2.5 py-0.5 rounded-full text-xs font-bold ${
                            log.action === 'ROLE_CHANGED'
                              ? 'bg-sky-50 text-sky-700'
                              : 'bg-amber-50 text-amber-700'
                          }`}
                        >
                          {log.action === 'ROLE_CHANGED' ? '권한 변경' : '계정 상태'}
                        </span>
                      </td>
                      <td className="py-3.5 px-4 text-xs font-medium text-slate-700">
                        {log.actor_email}
                      </td>
                      <td className="py-3.5 px-4 text-xs font-semibold text-brand-navy">
                        {log.target_email}
                      </td>
                      <td className="py-3.5 px-4 text-xs text-slate-700">
                        <span className="px-1.5 py-0.5 rounded bg-slate-100 text-slate-600 font-mono">
                          {log.before_value || '-'}
                        </span>{' '}
                        →{' '}
                        <span className="px-1.5 py-0.5 rounded bg-emerald-50 text-emerald-700 font-mono font-bold">
                          {log.after_value || '-'}
                        </span>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
