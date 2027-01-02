package controller

import (
	"errors"
	"fmt"
	"slices"
	"strings"
)

// Declarable is the project and warehouse ids the resources of one Kubernetes namespace may declare, each entry an exact
// id or a prefix ending in `*` (`team-a-*`; `*` alone is every id). The operator is one identity at the catalog for
// every namespace it watches, so this list is what keeps one team from declaring another's objects.
type Declarable struct {
	Projects   []string `json:"projects"`
	Warehouses []string `json:"warehouses"`
}

// Scope is what each watched namespace may declare; a namespace it does not name may declare nothing.
type Scope map[string]Declarable

var errBadPattern = errors.New("an id pattern is an exact id or a prefix ending in *")

// Validate refuses a list entry that is empty or carries `*` anywhere but at its end.
func (s Scope) Validate() error {
	for namespace, declarable := range s {
		if err := validPatterns(namespace, slices.Concat(declarable.Projects, declarable.Warehouses)); err != nil {
			return err
		}
	}

	return nil
}

func validPatterns(namespace string, patterns []string) error {
	for _, pattern := range patterns {
		if pattern == "" || strings.Contains(strings.TrimSuffix(pattern, "*"), "*") {
			return fmt.Errorf("%w: %q of namespace %s", errBadPattern, pattern, namespace)
		}
	}

	return nil
}

// project says whether namespace may declare project id.
func (s Scope) project(namespace, id string) bool {
	return matches(s[namespace].Projects, id)
}

// warehouse says whether namespace may declare warehouse id.
func (s Scope) warehouse(namespace, id string) bool {
	return matches(s[namespace].Warehouses, id)
}

func matches(patterns []string, id string) bool {
	for _, pattern := range patterns {
		if prefix, ok := strings.CutSuffix(pattern, "*"); ok && strings.HasPrefix(id, prefix) || pattern == id {
			return true
		}
	}

	return false
}

// The chart values that list which namespaces may declare a kind.
const (
	watchList = "watchNamespaces"
	lockList  = "lockNamespaces"
)

// outOfScope is the message a resource reports whose namespace may not declare object, by the chart value listedIn.
func outOfScope(namespace, object, listedIn string) string {
	return fmt.Sprintf("namespace %s is not allowed to declare %s (the operator's %s list); this resource changes nothing",
		namespace, object, listedIn)
}

// LockScope is the project ids each namespace may declare locks of, by the patterns of Declarable. A namespace it does not
// name may declare none, the operator's own among them: whoever may write there could let themselves past a lock.
type LockScope map[string][]string

// Validate refuses what Scope.Validate does.
func (s LockScope) Validate() error {
	for namespace, projects := range s {
		if err := validPatterns(namespace, projects); err != nil {
			return err
		}
	}

	return nil
}

func (s LockScope) allows(namespace, project string) bool {
	return matches(s[namespace], project)
}
