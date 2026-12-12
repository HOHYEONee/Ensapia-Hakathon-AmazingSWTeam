"""Fold-local feature selection. Never inspect held-out rows in fit()."""
import numpy as np
from sklearn.base import BaseEstimator, TransformerMixin
from sklearn.impute import SimpleImputer
from sklearn.ensemble import RandomForestClassifier
from sklearn.utils.validation import check_is_fitted

MODES = ("full", "low_variance", "correlation", "importance")


class ColumnSelector(BaseEstimator, TransformerMixin):
    def __init__(self, mode="full", persona_count=8, seed=42, top_numeric=32):
        self.mode=mode
        self.persona_count=persona_count
        self.seed=seed
        self.top_numeric=top_numeric

    def fit(self, X, y=None):
        X=np.asarray(X,dtype=float)
        self.n_features_in_=X.shape[1]
        if self.mode not in MODES:
            raise ValueError("unknown feature selection mode")
        n=X.shape[1]-self.persona_count
        if not 0<=n<=X.shape[1]:
            raise ValueError("invalid persona column count")
        persona=list(range(n,X.shape[1]))
        keep=list(range(n))
        if self.mode!="full":
            # Scale-independent near-constant criterion, with NaN treated as a distinct state.
            keep=[j for j in keep if np.unique(X[:,j],return_counts=True,equal_nan=True)[1].max()/len(X)<0.995]
        if self.mode=="correlation":
            # Keep the earlier deterministic column; do not collapse distinct missingness patterns.
            selected=[]
            for j in sorted(keep,key=lambda k:(np.isnan(X[:,k]).mean(),k)):
                col=X[:,j]; mask=np.isfinite(col)
                redundant=False
                for k in selected:
                    other=X[:,k]
                    if np.array_equal(mask,np.isfinite(other)) and mask.sum()>=10:
                        a,b=col[mask],other[mask]
                        if np.std(a)>0 and np.std(b)>0 and abs(np.corrcoef(a,b)[0,1])>=0.98:
                            redundant=True
                            break
                if not redundant:
                    selected.append(j)
            keep=selected
        if self.mode=="importance" and len(keep)>self.top_numeric:
            # Training-fold-only supervised filter, fixed budget. Not a causal explanation.
            candidates=keep+persona
            imp=SimpleImputer(strategy="median",keep_empty_features=True)
            z=imp.fit_transform(X[:,candidates])
            model=RandomForestClassifier(n_estimators=120,max_depth=6,min_samples_leaf=4,
                                         random_state=self.seed,n_jobs=2)
            model.fit(z,y)
            keep=sorted(keep,key=lambda j:(-model.feature_importances_[candidates.index(j)],j))[:self.top_numeric]
        self.indices_=np.array(sorted(keep+persona),dtype=int)
        if not len(self.indices_):
            # The featureless ablation may degenerate on a tiny fold.
            self.indices_=np.array([0])
        return self

    def transform(self,X):
        check_is_fitted(self,"indices_")
        X=np.asarray(X,dtype=float)
        if X.shape[1]!=self.n_features_in_:
            raise ValueError("feature width mismatch")
        return X[:,self.indices_]
