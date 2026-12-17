import React, { useState, useEffect, useCallback, useRef } from 'react';
import { authApi, campaignsApi } from './api/client';
import AuthOnboardingPage from './pages/AuthOnboardingPage';
import WorkspaceLayout from './components/WorkspaceLayout';
import CampaignDashboardPage from './pages/CampaignDashboardPage';
import CampaignCreatePage from './pages/CampaignCreatePage';
import CandidateUploadPage from './pages/CandidateUploadPage';
import CampaignResultsPage from './pages/CampaignResultsPage';
import CandidateDetailPage from './pages/CandidateDetailPage';
import CandidateComparePage from './pages/CandidateComparePage';
import ApprovedCandidatesPage from './pages/ApprovedCandidatesPage';
import BrandDnaSettingsPage from './pages/BrandDnaSettingsPage';
import AccountSettingsPage from './pages/AccountSettingsPage';
import AdminDashboardPage from './pages/AdminDashboardPage';

export default function App() {
  const [user, setUser] = useState(null);
  const [booting, setBooting] = useState(true);

  const [view, setView] = useState('dashboard'); // 'dashboard' | 'create' | 'upload' | 'results' | 'detail' | 'compare' | 'approved' | 'dna' | 'settings'
  const [campaigns, setCampaigns] = useState([]);
  const [loadingCampaigns, setLoadingCampaigns] = useState(false);

  const [activeCampaign, setActiveCampaign] = useState(null);
  const [campaignResults, setCampaignResults] = useState([]);
  const [loadingResults, setLoadingResults] = useState(false);
  const [lastCostSummary, setLastCostSummary] = useState(null);
  const [lastUploadSummary, setLastUploadSummary] = useState(null);
  const [bgPendingCount, setBgPendingCount] = useState(0);

  const [activeCandidate, setActiveCandidate] = useState(null);
  const [detailOrigin, setDetailOrigin] = useState('results'); // 'results' | 'approved'
  const [compareIds, setCompareIds] = useState([]);
  const [cloneTemplate, setCloneTemplate] = useState(null);

  const campaignsRef = useRef(campaigns);
  campaignsRef.current = campaigns;
  const activeCampaignRef = useRef(activeCampaign);
  activeCampaignRef.current = activeCampaign;
  const campaignResultsRef = useRef(campaignResults);
  campaignResultsRef.current = campaignResults;
  const activeCandidateRef = useRef(activeCandidate);
  activeCandidateRef.current = activeCandidate;
  const detailOriginRef = useRef(detailOrigin);
  detailOriginRef.current = detailOrigin;
  const compareIdsRef = useRef(compareIds);
  compareIdsRef.current = compareIds;

  const navigateTo = useCallback((nextView, options = {}) => {
    const {
      replace = false,
      campaign = activeCampaignRef.current,
      candidate = activeCandidateRef.current,
      origin = detailOriginRef.current,
      compare = compareIdsRef.current,
    } = options;

    setView(nextView);

    if (typeof window === 'undefined') return;
    const historyState = {
      view: nextView,
      campaignId: campaign?.id ?? null,
      candidateId: candidate?.id ?? null,
      detailOrigin: origin,
      compareIds: Array.isArray(compare) ? compare : [],
    };
    const hash = `#/${nextView}`;
    if (replace) {
      window.history.replaceState(historyState, '', hash);
    } else {
      window.history.pushState(historyState, '', hash);
    }
  }, []);

  const fetchCampaigns = useCallback(async () => {
    setLoadingCampaigns(true);
    try {
      const list = await campaignsApi.list();
      setCampaigns(list);
    } catch {
      // ignore
    } finally {
      setLoadingCampaigns(false);
    }
  }, []);

  // F5 새로고침 시 JWT 토큰 검증 및 사용자·브랜드 DNA 자동 복원 + 초기 History 상태 등록
  useEffect(() => {
    if (typeof window !== 'undefined' && !window.history.state?.view) {
      window.history.replaceState(
        { view: 'dashboard', campaignId: null, candidateId: null, detailOrigin: 'results', compareIds: [] },
        '',
        '#/dashboard'
      );
    }

    const token = localStorage.getItem('influenceops_token');
    if (!token) {
      setBooting(false);
      return;
    }
    authApi
      .getMe()
      .then((me) => {
        setUser(me);
        fetchCampaigns();
      })
      .catch(() => {
        localStorage.removeItem('influenceops_token');
      })
      .finally(() => {
        setBooting(false);
      });
  }, [fetchCampaigns]);

  // 브라우저 뒤로가기(<) / 앞으로가기(>) popstate 이벤트 동기화
  useEffect(() => {
    const handlePopState = async (event) => {
      const st = event.state;
      if (!st || !st.view) {
        setView('dashboard');
        return;
      }

      if (st.detailOrigin) setDetailOrigin(st.detailOrigin);
      if (Array.isArray(st.compareIds)) setCompareIds(st.compareIds);

      const needsCampaign = ['upload', 'results', 'detail', 'compare'].includes(st.view);
      let targetCamp = activeCampaignRef.current;

      if (st.campaignId) {
        const matched = campaignsRef.current.find((c) => c.id === st.campaignId);
        if (matched) {
          targetCamp = matched;
          setActiveCampaign(matched);
        }
      }

      if (needsCampaign && !targetCamp) {
        setView('dashboard');
        return;
      }

      if (st.campaignId && ['results', 'detail', 'compare'].includes(st.view)) {
        const isDifferentCampaign = activeCampaignRef.current?.id !== st.campaignId;
        if (isDifferentCampaign || campaignResultsRef.current.length === 0) {
          try {
            const rows = await campaignsApi.getResults(st.campaignId);
            setCampaignResults(rows);
            if (st.candidateId) {
              const cand = rows.find((r) => r.id === st.candidateId);
              if (cand) setActiveCandidate(cand);
            }
          } catch {
            // ignore restore fetch error
          }
        } else if (st.candidateId) {
          const cand = campaignResultsRef.current.find((r) => r.id === st.candidateId);
          if (cand) setActiveCandidate(cand);
        }
      }

      if (st.view === 'detail' && !st.candidateId && !activeCandidateRef.current) {
        setView('results');
        return;
      }

      setView(st.view);
    };

    window.addEventListener('popstate', handlePopState);
    return () => window.removeEventListener('popstate', handlePopState);
  }, []);

  const handleAuthSuccess = (userInfo) => {
    setUser(userInfo);
    navigateTo('dashboard', { replace: true, campaign: null, candidate: null, compare: [] });
    fetchCampaigns();
  };

  const handleLogout = () => {
    localStorage.removeItem('influenceops_token');
    setUser(null);
    setCampaigns([]);
    setActiveCampaign(null);
    setCampaignResults([]);
    navigateTo('dashboard', { replace: true, campaign: null, candidate: null, compare: [] });
  };

  const handleSelectCampaign = async (campaign, targetView = 'results') => {
    setActiveCampaign(campaign);
    setLastCostSummary(null);
    setLastUploadSummary(null);
    setCompareIds([]);
    if (targetView === 'upload') {
      navigateTo('upload', { campaign, candidate: null, compare: [] });
      return;
    }
    navigateTo('results', { campaign, candidate: null, compare: [] });
    setLoadingResults(true);
    try {
      const rows = await campaignsApi.getResults(campaign.id);
      setCampaignResults(rows);
    } catch {
      setCampaignResults([]);
    } finally {
      setLoadingResults(false);
    }
  };

  const handleCampaignCreated = (created) => {
    setCampaigns((prev) => [created, ...prev]);
    setActiveCampaign(created);
    navigateTo('upload', { campaign: created, candidate: null, compare: [] });
  };

  const handleAnalysisComplete = async (uploadRes, remainingIds = []) => {
    navigateTo('results');
    setLoadingResults(true);
    setLastCostSummary(uploadRes?.cost_summary || null);
    setLastUploadSummary(
      uploadRes
        ? {
            message: uploadRes.message,
            requested_count: uploadRes.requested_count ?? uploadRes.total_uploaded ?? 0,
            duplicate_skipped_count: uploadRes.duplicate_skipped_count ?? 0,
            newly_analyzed_count: uploadRes.newly_analyzed_count ?? uploadRes.total_uploaded ?? 0,
            cumulative_total_count: uploadRes.cumulative_total_count ?? 0,
          }
        : null
    );
    const targetCampaignId = uploadRes?.campaign_id || activeCampaign?.id;
    try {
      if (targetCampaignId) {
        const fullRows = await campaignsApi.getResults(targetCampaignId);
        setCampaignResults(fullRows);
      } else {
        setCampaignResults(uploadRes?.results || []);
      }
    } catch {
      setCampaignResults(uploadRes?.results || []);
    } finally {
      setLoadingResults(false);
    }
    fetchCampaigns();

    // [UX v3 #4] 5명 초과 잔여 후보 백그라운드 5명 단위 점진적 분석
    if (targetCampaignId && Array.isArray(remainingIds) && remainingIds.length > 0) {
      let left = [...remainingIds];
      setBgPendingCount(left.length);
      while (left.length > 0) {
        const chunk = left.slice(0, 5);
        left = left.slice(5);
        try {
          await campaignsApi.analyzeDiscovered(targetCampaignId, chunk);
          const updatedRows = await campaignsApi.getResults(targetCampaignId);
          setCampaignResults(updatedRows);
          fetchCampaigns();
        } catch {
          // ignore chunk failure and proceed to next
        }
        setBgPendingCount(left.length);
      }
    }
  };

  const handleDecisionUpdated = (resultId, newApprovalState) => {
    setCampaignResults((prev) =>
      prev.map((r) => (r.id === resultId ? { ...r, approval_state: newApprovalState } : r))
    );
    if (activeCandidate && activeCandidate.id === resultId) {
      setActiveCandidate((prev) => ({ ...prev, approval_state: newApprovalState }));
    }
  };

  const handleCandidateUpdated = (resultId, patch) => {
    setCampaignResults((prev) =>
      prev.map((r) => (r.id === resultId ? { ...r, ...patch } : r))
    );
    if (activeCandidate && activeCandidate.id === resultId) {
      setActiveCandidate((prev) => ({ ...prev, ...patch }));
    }
  };

  const handleResultsDeleted = (deletedIds) => {
    const idSet = new Set(deletedIds);
    setCampaignResults((prev) => prev.filter((r) => !idSet.has(r.id)));
    setCompareIds((prev) => prev.filter((id) => !idSet.has(id)));
    fetchCampaigns();
  };

  if (booting) {
    return (
      <div className="min-h-screen bg-brand-bg flex items-center justify-center text-sm text-slate-500">
        세션을 복원하고 있습니다...
      </div>
    );
  }

  if (!user) {
    return <AuthOnboardingPage onAuthSuccess={handleAuthSuccess} />;
  }

  const activeMenuMap = {
    dashboard: 'campaigns',
    create: 'campaigns',
    upload: 'campaigns',
    results: 'campaigns',
    detail: 'campaigns',
    compare: 'campaigns',
    approved: 'approved',
    dna: 'dna',
    settings: 'settings',
    admin: 'admin',
  };

  const breadcrumbMap = {
    dashboard: '캠페인 대시보드',
    create: '새 캠페인 만들기',
    upload: '후보 업로드',
    results: activeCampaign ? `${activeCampaign.title} / 분석 결과` : '분석 결과',
    detail: activeCandidate ? `후보 상세 / @${activeCandidate.instagram_id}` : '후보 상세',
    compare: '후보 2인 비교',
    approved: '선정 후보 관리',
    dna: '브랜드 DNA',
    settings: '계정 및 워크스페이스 설정',
    admin: '관리자 운영 콘솔',
  };

  return (
    <WorkspaceLayout
      user={user}
      activeMenu={activeMenuMap[view] || 'campaigns'}
      campaignCount={campaigns.length}
      breadcrumb={breadcrumbMap[view] || '캠페인'}
      onLogout={handleLogout}
      onNavigate={(menuId) => {
        if (menuId === 'campaigns') {
          navigateTo('dashboard');
          fetchCampaigns();
        } else {
          navigateTo(menuId);
        }
      }}
    >
      {view === 'dashboard' && (
        <CampaignDashboardPage
          user={user}
          campaigns={campaigns}
          loading={loadingCampaigns}
          onCreateClick={() => {
            setCloneTemplate(null);
            navigateTo('create');
          }}
          onCloneCampaign={(camp) => {
            setCloneTemplate(camp);
            navigateTo('create');
          }}
          onRefreshCampaigns={fetchCampaigns}
          onSelectCampaign={handleSelectCampaign}
          onGoToDna={() => navigateTo('dna')}
        />
      )}

      {view === 'create' && (
        <CampaignCreatePage
          user={user}
          template={cloneTemplate}
          onBack={() => {
            setCloneTemplate(null);
            navigateTo('dashboard');
          }}
          onCreated={(created) => {
            setCloneTemplate(null);
            handleCampaignCreated(created);
          }}
        />
      )}

      {view === 'upload' && activeCampaign && (
        <CandidateUploadPage
          campaign={activeCampaign}
          onBack={() => navigateTo('dashboard')}
          onBackToForm={() => navigateTo('create')}
          onAnalysisComplete={handleAnalysisComplete}
        />
      )}

      {view === 'results' && activeCampaign && (
        <CampaignResultsPage
          campaign={activeCampaign}
          campaigns={campaigns}
          results={campaignResults}
          costSummary={lastCostSummary}
          uploadSummary={lastUploadSummary}
          bgPendingCount={bgPendingCount}
          onDismissUploadSummary={() => setLastUploadSummary(null)}
          onResultsReplaced={(newRows) => setCampaignResults(newRows)}
          onDiscoveryAnalyzeComplete={handleAnalysisComplete}
          loading={loadingResults}
          compareIds={compareIds}
          onChangeCompareIds={setCompareIds}
          onUploadMore={() => navigateTo('upload')}
          onDecisionUpdated={handleDecisionUpdated}
          onCandidateUpdated={handleCandidateUpdated}
          onResultsDeleted={handleResultsDeleted}
          onRefreshCampaigns={fetchCampaigns}
          onSelectCampaign={handleSelectCampaign}
          onCompareSelected={(ids) => {
            setCompareIds(ids);
            navigateTo('compare', { compare: ids });
          }}
          onOpenDetail={(r) => {
            setDetailOrigin('results');
            setActiveCandidate(r);
            navigateTo('detail', { candidate: r, origin: 'results' });
          }}
        />
      )}

      {view === 'detail' && activeCampaign && activeCandidate && (
        <CandidateDetailPage
          campaign={activeCampaign}
          candidate={activeCandidate}
          allCandidates={campaignResults}
          compareIds={compareIds}
          onBack={() => navigateTo(detailOrigin === 'approved' ? 'approved' : 'results')}
          onDecisionUpdated={handleDecisionUpdated}
          onCandidateUpdated={handleCandidateUpdated}
          onStartCompare={(ids) => {
            setCompareIds(ids);
            navigateTo('compare', { compare: ids });
          }}
        />
      )}

      {view === 'compare' && activeCampaign && (
        <CandidateComparePage
          campaign={activeCampaign}
          selectedIds={compareIds}
          allCandidates={campaignResults}
          onUpdateCompareIds={setCompareIds}
          onBack={() => navigateTo('results')}
          onDecisionUpdated={handleDecisionUpdated}
        />
      )}

      {view === 'approved' && (
        <ApprovedCandidatesPage
          user={user}
          campaigns={campaigns}
          onDecisionUpdated={handleDecisionUpdated}
          onCandidateUpdated={handleCandidateUpdated}
          onSelectDetail={(campObj, cand) => {
            setDetailOrigin('approved');
            setActiveCampaign(campObj);
            setActiveCandidate(cand);
            navigateTo('detail', { campaign: campObj, candidate: cand, origin: 'approved' });
            if (campObj?.id) {
              campaignsApi
                .getResults(campObj.id)
                .then((rows) => setCampaignResults(rows))
                .catch(() => {});
            }
          }}
        />
      )}

      {view === 'dna' && (
        <BrandDnaSettingsPage
          user={user}
          onBack={() => navigateTo('dashboard')}
          onUpdateLocalDna={(updated) => setUser((prev) => ({ ...prev, ...updated }))}
        />
      )}

      {view === 'settings' && (
        <AccountSettingsPage
          user={user}
          onGoToDna={() => navigateTo('dna')}
          onLogout={handleLogout}
        />
      )}

      {view === 'admin' && (
        <AdminDashboardPage
          user={user}
          onBack={() => navigateTo('dashboard')}
        />
      )}
    </WorkspaceLayout>
  );
}
