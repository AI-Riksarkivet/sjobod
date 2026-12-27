package main

import (
	"dagger/sjobod/internal/dagger"
)

// debianImage is the system of the lanes that need no Python. scripts/prod_render_check.sh needs its GNU grep and awk,
// where busybox has its own.
const debianImage = "debian:trixie-slim"

// miseBinary is where a lane keeps mise itself, for the starter bin/mise to run instead of downloading it.
const miseBinary = "/usr/local/bin/mise"

// withTools gives a container the programs `names` lists, each at the version mise.toml pins. TOOLS_PATH tells the Makefile
// and scripts/tools.sh that they are there.
func withTools(src *dagger.Directory, names ...string) dagger.WithContainerFunc {
	return func(c *dagger.Container) *dagger.Container {
		for _, name := range names {
			c = c.WithFile("/usr/local/bin/"+name, pinnedTool(src, name), dagger.ContainerWithFileOpts{Permissions: 0o755})
		}
		return c.WithEnvVariable("TOOLS_PATH", "/usr/local/bin")
	}
}

// pinnedTool is one program, downloaded for this machine's architecture and checked against mise.lock.
func pinnedTool(src *dagger.Directory, name string) *dagger.File {
	return miseBase(src).
		WithEnvVariable("MISE_ENABLE_TOOLS", name).
		WithExec([]string{"bin/mise", "install"}).
		WithExec([]string{"sh", "-c", "cp \"$(bin/mise which " + name + ")\" /program"}).
		File("/program")
}

// miseBase has mise and the files that pin the tools, and no other file, so that only a change of a pin downloads again.
func miseBase(src *dagger.Directory) *dagger.Container {
	return dag.Container().
		From(debianImage).
		WithExec([]string{"apt-get", "update"}).
		WithExec([]string{"apt-get", "install", "-y", "--no-install-recommends", "curl", "ca-certificates"}).
		WithWorkdir("/pins").
		WithFile("mise.toml", src.File("mise.toml")).
		WithFile("mise.lock", src.File("mise.lock")).
		WithFile("bin/mise", src.File("bin/mise"), dagger.ContainerWithFileOpts{Permissions: 0o755}).
		WithEnvVariable("MISE_TRUSTED_CONFIG_PATHS", "/pins").
		WithEnvVariable("MISE_INSTALL_PATH", miseBinary).
		WithExec([]string{"bin/mise", "--version"})
}
