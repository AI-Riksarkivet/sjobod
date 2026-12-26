// Package operator holds the generate step that writes the deep copies, the resource definitions and the Role from the
// code's markers.
package operator

//go:generate go tool controller-gen object paths=./api/...
//go:generate go tool controller-gen crd paths=./api/... output:crd:dir=./charts/sjobod-operator-crds/templates
//go:generate go tool controller-gen rbac:roleName=sjobod-operator paths=./... output:rbac:dir=./charts/sjobod-operator/files
